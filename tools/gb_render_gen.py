#!/usr/bin/env python3
"""Game Boy / Game Boy Color driving-screen renderer data generator (Road Race).

    python -I -B tools/gb_render_gen.py            # write src/gb/gen/ + build/gb_render/refs/
    python -I -B tools/gb_render_gen.py --no-refs  # data only

Reads the accepted asset data in assets/gb/ (never edits it) and writes the renderer's C data into
src/gb/gen/:

    gb_render_meta.json          constants for the Python reference (tools/gb_render_ref.py)
    gb_render_data.h/.c          fixed tables (bank 0; also compiled by the host check)
    gb_render_bN.c               banked ROM data files (#pragma bank N; N from GB_RENDER_BANK_* in the header)
    build/gb_render/refs/*.png   expected static frames (day/night, GBC/DMG, + message) for tests/gb/driving_check.mjs

Data model (see docs/GB_STAGE0_MEASUREMENTS.md):
  * Source picture = 256 x 256 px, 32x32 BG map.  Rows 0..31 dashboard, 32..119 road base (lines
    97..184), 120..207 marking-on variants, 208..235 road second windows (lines 83..96 A/B),
    236..255 horizon pool (20 slots).  Playfield tiles are *source-index* tiles: pixel value 0..3 =
    Atari colour index (COLBK, COLPF0, COLPF1, COLPF2).  GBC colours = palette RAM per region
    (palette 0 horizon rows, palette 1 road + mixed tile row 29) rewritten by the STAT ISR at the
    road start / band starts; DMG colours = BGP per line from the theme's colour->shade table and
    the line's colour registers.  Dashboard tiles are GBC palette-index tiles (3 dash palettes) and
    DMG shade-encoded tiles.
  * Tile ids (both modes, <= 181 of 256): 0 blank, 1..36 fixed playfield, 37..73 horizon pool
    (max 37 tiles, loaded per set), 74..153 dashboard cells (80 dedicated slots), 154..180 message
    glyphs (27).  DMG LCDC.4 = 0: ids 0..127 -> $9000, ids 128..255 -> $8800 (shared with sprites).
  * Horizon sets (31: mesa terrain 9..14, skyline city 0..24) carry the 3 horizon tile rows
    (29..31, including the fixed road halves of row 29) and their 96 map cells; loaded at runtime.
  * Row constants: road line L (83..184) window start s = 192*CANON[L] + 40 - p_k, p_k = ZP($E5-2k);
    SCX = s - base(row); K = 192*CANON[L] + 40 - base.  Horizon window start w0 = 4*(LMS & $7FF)
    + 16 - (ZP($07) & 7).  Both validated against the validated road model decode on all traces
    (tools/gb_host_render.py).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import gb_assets as G  # noqa: E402
import gb_assets_core as core  # noqa: E402
import gb_render_ref as R  # noqa: E402

A = G.OUT
GEN = ROOT / "src" / "gb" / "gen"
REFS = ROOT / "build" / "gb_render" / "refs"
ATARI = ROOT / "assets" / "atari" / "extracted"
DMG_SHADES = [(155, 188, 15), (139, 172, 15), (48, 98, 48), (15, 56, 15)]

# tile id layout (both modes)
T_BLANK = 0
T_FIXED = 1
N_FIXED_MAX = 36
T_POOL = T_FIXED + N_FIXED_MAX          # 37
N_POOL_MAX = 37
T_DASH = T_POOL + N_POOL_MAX             # 74
T_GLYPH = T_DASH + 80                    # 154
N_TILE_MAX = T_GLYPH + 27                # 181

PAL_HZ, PAL_ROAD, PAL_TEXT, PAL_YEL, PAL_RED, PAL_MSG = 0, 1, 2, 3, 4, 5


# --------------------------------------------------------------------------- helpers
def jload(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def unpack_rows(b, n):
    out = np.zeros((n, 256), dtype=np.uint8)
    for i in range(n):
        row = np.frombuffer(b[i * 64:(i + 1) * 64], dtype=np.uint8)
        for k in range(4):
            out[i, k::4] = (row >> (6 - 2 * k)) & 3
    return out


def unpack_row(b):
    row = np.frombuffer(bytes(b), dtype=np.uint8)
    out = np.empty(256, dtype=np.uint8)
    for k in range(4):
        out[k::4] = (row >> (6 - 2 * k)) & 3
    return out


def tile_from_idx(idx):
    """8x8 index array (0..3) -> GB 2bpp tile, row-interleaved (bit0 plane, bit1 plane)."""
    out = bytearray()
    for y in range(8):
        lo = hi = 0
        for x in range(8):
            v = int(idx[y, x]) & 3
            lo = (lo << 1) | (v & 1)
            hi = (hi << 1) | ((v >> 1) & 1)
        out.append(lo)
        out.append(hi)
    return bytes(out)


def tile_from_asset(t):
    """assets/gb tile layout (8 bytes plane0 + 8 bytes plane1) -> GB row-interleaved."""
    out = bytearray()
    for y in range(8):
        out.append(t[y])
        out.append(t[8 + y])
    return bytes(out)


def decode_gb_tile(t):
    idx = np.zeros((8, 8), dtype=np.uint8)
    for y in range(8):
        lo, hi = t[y * 2], t[y * 2 + 1]
        for x in range(8):
            idx[y, x] = ((lo >> (7 - x)) & 1) | (((hi >> (7 - x)) & 1) << 1)
    return idx


def rgb555(c):
    r, g, b = (int(v) for v in c)
    return (r >> 3) | ((g >> 3) << 5) | ((b >> 3) << 10)


def word_rgb(w):
    return ((w & 31) << 3, ((w >> 5) & 31) << 3, ((w >> 10) & 31) << 3)


def dist2(a, b):
    return sum((int(a[i]) - int(b[i])) ** 2 for i in range(3))


def emit_u8(name, data, per=16, hexfmt=False):
    vals = list(data)
    lines = [f"const uint8_t {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), per):
        chunk = vals[i:i + per]
        if hexfmt:
            lines.append("    " + ",".join(f"0x{v:02X}" for v in chunk) + ",")
        else:
            lines.append("    " + ",".join(str(int(v)) for v in chunk) + ",")
    lines.append("};")
    return "\n".join(lines)


def emit_u16(name, data, per=12):
    vals = list(data)
    lines = [f"const uint16_t {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), per):
        lines.append("    " + ",".join(str(int(v)) for v in vals[i:i + per]) + ",")
    lines.append("};")
    return "\n".join(lines)


# --------------------------------------------------------------------------- asset loading
class Assets:
    def __init__(self):
        core.GB = G
        core._init_img(G)
        self.pal_doc = jload(A / "palettes.json")
        self.pal_rgb = [tuple(int(v) for v in c) for c in self.pal_doc["atari_palette_rgb"]]
        self.pal555 = [rgb555(c) for c in self.pal_rgb]
        self.dmg_shades = [tuple(int(v) for v in c) for c in self.pal_doc["dmg"]["shades"]]
        assert self.dmg_shades == DMG_SHADES
        self.shade_day = self._shade_table(G.DAY_SHADE)
        self.shade_night = self._shade_table(G.NIGHT_SHADE)
        rep = jload(ROOT / "shots" / "gb_mockups" / "mockup_report.json")
        self.dash_pal = []
        for nm in ("dash/text", "dash/yellow", "dash/red"):
            cols = [tuple(int(v) & 0xF8 for v in c) for c in rep["images"]["gbc_driving_day"]["palettes"][nm]]
            assert cols == [tuple(int(v) & 0xF8 for v in c) for c in
                            rep["images"]["gbc_driving_night"]["palettes"][nm]]
            self.dash_pal.append([rgb555(c) for c in cols])
        msgs = jload(A / "messages.json")
        self.msg_doc = msgs
        mc = msgs["message_colours_day"]
        self.msg_words = [rgb555(mc["bg_rgb"]), rgb555(mc["fg_rgb"]), 0, 0]
        bg_sh = G.DAY_SHADE.get(tuple(mc["bg_rgb"]))
        fg_sh = G.DAY_SHADE.get(tuple(mc["fg_rgb"]))
        if bg_sh is None:
            lum = 0.3 * mc["bg_rgb"][0] + 0.59 * mc["bg_rgb"][1] + 0.11 * mc["bg_rgb"][2]
            bg_sh = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
        if fg_sh is None:
            lum = 0.3 * mc["fg_rgb"][0] + 0.59 * mc["fg_rgb"][1] + 0.11 * mc["fg_rgb"][2]
            fg_sh = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
        self.msg_bgp = R.pack_bgp([bg_sh, fg_sh, 0, 0])
        self.msg_bg_shade, self.msg_fg_shade = bg_sh, fg_sh
        self.road_doc = jload(A / "road.json")
        self.hz_doc = jload(A / "horizon.json")
        self.dash_doc = jload(A / "dashboard.json")
        self.patterns = (A / "dashboard_patterns.bin").read_bytes()
        self.n_pat = len(self.patterns) // 64
        self.pat_bytes = [self.patterns[i * 64:(i + 1) * 64] for i in range(self.n_pat)]
        self.pid_by_bytes = {b: i for i, b in enumerate(self.pat_bytes)}
        self.canon = G.road_canonical()
        self.day_state = core.day_state(G)
        self.night_state = core.night_state(G)
        self.dash_model = core.DashModel(G)
        self.dcols = {"day": self.dash_model.render_cols(self.day_state["ram"]),
                      "night": self.dash_model.render_cols(self.night_state["ram"])}
        # Atari colour tables (the reference reads them from the meta JSON; C gets them in fixed data)
        img = G.rm.load_image()
        self.t91e1 = bytes(img[0x91E1:0x91E1 + 72])
        self.t90e1 = bytes(img[0x90E1:0x90E1 + 45])
        self.city = bytes(img[0x4592:0x4628])
        self.t1400 = bytes(img[0x1400:0x1500])
        self.tile_cache = {}

    def _shade_table(self, smap):
        out = bytearray(128)
        for i, c in enumerate(self.pal_rgb):
            s = smap.get(tuple(c))
            if s is None:
                lum = 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
                s = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
            out[i] = s
        return bytes(out)

    # --- dashboard pattern encoders -------------------------------------------------------
    def enc_gbc(self, pat_bytes):
        """64 raw Atari colour bytes -> (tile16, palette index 0..2) using the 3 dash palettes."""
        rgb = [self.pal_rgb[b >> 1] for b in pat_bytes]
        best = None
        for pi, cols in enumerate(self.dash_pal):
            cols8 = [word_rgb(w) for w in cols]
            mp = [min(range(4), key=lambda q: dist2(c, cols8[q])) for c in rgb]
            cost = sum(dist2(rgb[i], cols8[mp[i]]) for i in range(64))
            if best is None or cost < best[0]:
                best = (cost, pi, mp)
        _, pi, mp = best
        idx = np.array(mp, dtype=np.uint8).reshape(8, 8)
        return tile_from_idx(idx), pi

    def enc_dmg(self, pat_bytes, theme):
        shade = self.shade_day if theme == 0 else self.shade_night
        idx = np.array([shade[b >> 1] for b in pat_bytes], dtype=np.uint8).reshape(8, 8)
        return tile_from_idx(idx)

    def pat_tiles(self):
        """All 564 raw patterns encoded: (gbc tiles + pal, dmg tiles)."""
        if not hasattr(self, "_pt"):
            g_tiles, g_pal, d_tiles = [], bytearray(), []
            for pb in self.pat_bytes:
                t, pi = self.enc_gbc(pb)
                g_tiles.append(t)
                g_pal.append(pi)
                d_tiles.append(self.enc_dmg(pb, 0))
                assert self.enc_dmg(pb, 1) == d_tiles[-1], "dashboard shade encoding must be theme independent"
            self._pt = (b"".join(g_tiles), bytes(g_pal), b"".join(d_tiles))
        return self._pt


# --------------------------------------------------------------------------- meta
def build_meta(assets):
    road = assets.road_doc
    meta_road = {"ka": [], "kb": [], "rowa": [], "rowb": []}
    for L in range(83, 185):
        info = road["lines"][str(L)]
        ea = info["rows"][0]
        sp = 192 * assets.canon[L] + 40
        ka = sp - ea["base"]
        rowa = ea["map_row"]
        kb = ka
        rowb = 0xFF
        if len(info["rows"]) > 1:
            eb = info["rows"][1]
            kb = sp - eb["base"]
            rowb = eb["map_row"]
        assert 0 <= ka < 65536 and 0 <= kb < 65536
        meta_road["ka"].append(int(ka))
        meta_road["kb"].append(int(kb))
        meta_road["rowa"].append(int(rowa))
        meta_road["rowb"].append(int(rowb))
    meta_hz = {"s0": [], "kmin": [], "kmax": [], "blank": [], "slots": []}
    for t in range(9, 15):
        info = assets.hz_doc["mesa"][str(t)]
        _add_hz(meta_hz, info)
    for c in range(25):
        info = assets.hz_doc["skyline"][str(c)]
        _add_hz(meta_hz, info)
    mark_on = []
    img = G.rm.load_image()
    for phase in range(16):
        table = 0x94EA if phase < 8 else 0x92F4
        mask = img[0x93EA + phase]
        row = []
        for s in range(44):
            row.append(1 if (img[table + s] & mask) else 0)
        mark_on.append(row)
    assert len(meta_road["ka"]) == 102 and len(meta_hz["s0"]) == 31 and len(mark_on) == 16
    return {
        "road": meta_road, "hz": meta_hz, "mark_on": mark_on,
        "vbi": {"t91e1": list(assets.t91e1), "t90e1": list(assets.t90e1), "city": list(assets.city),
                "t1400": list(assets.t1400)},
        "pal555": [int(w) for w in assets.pal555],
        "shade": [[int(v) for v in assets.shade_day], [int(v) for v in assets.shade_night]],
        "msg_words": [int(w) for w in assets.msg_words], "msg_bgp": assets.msg_bgp,
        "msg_shades": [assets.msg_bg_shade, assets.msg_fg_shade],
        "dash_pal": [[int(w) for w in p] for p in assets.dash_pal],
    }


def _add_hz(out, info):
    slots = [0xFF] * 20
    for i, v in enumerate(info["slots"]):
        if i >= 20:
            break
        slots[i] = 0xFF if v is None else int(v)
    out["s0"].append(int(info["s0"]))
    out["kmin"].append(int(info["kmin"]))
    out["kmax"].append(int(info["kmax"]))
    out["blank"].append(int(info["blank_slot"]))
    out["slots"].append(slots)


# --------------------------------------------------------------------------- tile/map build
def build_tiles(assets):
    road_b = (A / "road_rows.bin").read_bytes()
    rows_road = unpack_rows(road_b, 204)          # map rows 32..235
    fixed_rows = {32 + i: rows_road[i] for i in range(200)}   # rows 32..231
    # fixed tiles: tile rows 4..28
    fixed_tiles = []
    fixed_ids = {}
    fixed_map = bytearray(25 * 32)
    for ty in range(4, 29):
        for tx in range(32):
            blk = np.stack([fixed_rows[ty * 8 + y][tx * 8:tx * 8 + 8] for y in range(8)])
            key = blk.tobytes()
            tid = fixed_ids.get(key)
            if tid is None:
                tid = T_FIXED + len(fixed_tiles)
                assert len(fixed_tiles) < N_FIXED_MAX
                fixed_ids[key] = tid
                fixed_tiles.append(tile_from_idx(blk))
            fixed_map[(ty - 4) * 32 + tx] = tid
    assert len(fixed_tiles) == N_FIXED_MAX, f"fixed tile count {len(fixed_tiles)} != {N_FIXED_MAX}"
    # horizon sets: merged rows 232..255 (fixed rows 232..235 + set rows 236..255)
    mesa_b = (A / "horizon_mesa.bin").read_bytes()
    sky_b = (A / "horizon_skyline.bin").read_bytes()
    sets = []
    for kind, key in ([("mesa", t) for t in range(9, 15)] + [("sky", c) for c in range(25)]):
        rows = {232 + i: rows_road[200 + i] for i in range(4)}   # rows 232..235 (map row - 32 = 200..203)
        if kind == "mesa":
            base = (key - 9) * 20 * 64
            for s in range(20):
                rows[236 + s] = unpack_row(mesa_b[base + s * 64:base + (s + 1) * 64])
        else:
            base = key * 20 * 64
            for s in range(20):
                rows[236 + s] = unpack_row(sky_b[base + s * 64:base + (s + 1) * 64])
        tiles = []
        ids = {}
        mp = bytearray(96)
        for ti in range(3):
            ty = 29 + ti
            for tx in range(32):
                blk = np.stack([rows[ty * 8 + y][tx * 8:tx * 8 + 8] for y in range(8)])
                key_b = blk.tobytes()
                tid = ids.get(key_b)
                if tid is None:
                    tid = len(tiles)
                    assert tid < N_POOL_MAX, f"pool tile count overflow set {kind} {key}"
                    ids[key_b] = tid
                    tiles.append(tile_from_idx(blk))
                mp[ti * 32 + tx] = T_POOL + tid
        sets.append({"kind": kind, "key": key, "tiles": b"".join(tiles), "count": len(tiles), "map": bytes(mp)})
    assert len(sets) == 31
    return {"fixed_tiles": b"".join(fixed_tiles), "fixed_map": bytes(fixed_map), "sets": sets}


def build_dashboard(assets):
    """Base cells per theme (raw dcols re-encoded with the 3 dash palettes / shade map), base pids."""
    out = {"base_tiles": {"gbc": [], "dmg": []}, "base_pal": [], "base_pid": []}
    for ti, theme in enumerate(("day", "night")):
        dcols = assets.dcols[theme]
        tiles_g, tiles_d, pal, pids = [], [], bytearray(), []
        for ty in range(4):
            for tx in range(20):
                cell = dcols[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes()
                tg, pi = assets.enc_gbc(cell)
                tiles_g.append(tg)
                tiles_d.append(assets.enc_dmg(cell, ti))
                pal.append(pi)
                pids.append(assets.pid_by_bytes.get(cell, 0xFFFF))
        out["base_tiles"]["gbc"].append(b"".join(tiles_g))
        out["base_tiles"]["dmg"].append(b"".join(tiles_d))
        out["base_pal"].append(bytes(pal))
        out["base_pid"].append(pids)
    return out


def build_messages(assets):
    msgs = assets.msg_doc
    c2t = {int(k): int(v) for k, v in msgs["char_to_tile"].items()}
    names = [f"msg{i}" for i in range(14)] + ["attract_8A0C", "attract_8A1B"]
    rows = []
    for nm in names:
        codes = msgs["lines"][nm]["codes"]
        row = []
        for c in codes:
            t = c2t[c & 0x3F]
            row.append(0 if t == 0 and c == 0 else t)
        # window cell value = glyph tile index 0..27 (0 = space glyph); tile id = T_GLYPH + index
        rows.append(row)
    gb = (A / "message_glyphs.bin").read_bytes()
    glyph_tiles = b"".join(tile_from_asset(gb[i * 16:(i + 1) * 16]) for i in range(27))
    # glyph 27 = 'X': none of the 27 extracted message glyphs is an X (no message uses one); the
    # same 8x8 colour-1 style as the accepted glyphs lets the pause entry read EXIT.  Tile id 181
    # (GB_TILE_GLYPH + 27) is the last free BG id on both machines (DMG hardware slot 181).
    glyph_tiles += bytes([0x00, 0x00, 0x66, 0x00, 0x3C, 0x00, 0x18, 0x00,
                          0x18, 0x00, 0x3C, 0x00, 0x66, 0x00, 0x00, 0x00])
    c2t[56] = 27                              # Atari code 56 = 'X' -> glyph 27

    def text_row(text):
        codes = [0] * 16
        start = (16 - len(text)) // 2
        for i, ch in enumerate(text):
            codes[start + i] = 0 if ch == " " else 33 + ord(ch) - ord("A")
        return [0 if c == 0 else c2t[c & 0x3F] for c in codes]

    # pause-menu rows 16..18, after the 16 message lines: PAUSE / RESUME / EXIT
    for txt in ("PAUSE", "RESUME", "EXIT"):
        rows.append(text_row(txt))
    return {"rows": rows, "glyph_tiles": glyph_tiles}


def build_dynamic(assets):
    """Dynamic dashboard pattern banks + records + masks for value-driven cell updates."""
    d = assets.dash_doc
    cells = d["cells"]
    g_tiles, g_pal, d_tiles = assets.pat_tiles()
    # var ids
    var_names = ["fuel", "blink", "mph", "rpm", "timer0", "timer1", "timer2", "timer3",
                 "mph0", "mph1", "mph2", "radar", "lowfuel", "odo0", "odo1", "odo2", "odo3", "rpm0", "rpm1"]
    multi_supported = {29, 35, 70}
    multi_excluded = {24}
    recs = []
    pats = []
    masks = bytearray()
    for ci, cell in enumerate(cells):
        vs = cell["vars"]
        if not vs:
            continue
        if ci in multi_excluded:
            continue
        if len(vs) > 1:
            assert ci in multi_supported, f"unexpected multi-var cell {ci}"
        base = cell["base"]
        for var in sorted(vs.keys()):
            vals = vs[var]
            vals = [int(v) for v in vals]
            # pattern-id list with base at index 0? Keep the per-value mapping; value index = index.
            rec = {"cell": ci, "var": var_names.index(var), "count": len(vals),
                   "pats_off": len(pats), "mask_off": 0xFFFF}
            pats.extend(vals)
            if len(vs) > 1:
                m = np.zeros((8, 8), dtype=bool)
                for p in vals:
                    if p != base:
                        pb = np.frombuffer(assets.pat_bytes[p], dtype=np.uint8).reshape(8, 8)
                        bb = np.frombuffer(assets.pat_bytes[base], dtype=np.uint8).reshape(8, 8)
                        m |= (pb != bb)
                rec["mask_off"] = len(masks)
                for y in range(8):
                    b = 0
                    for x in range(8):
                        if m[y, x]:
                            b |= 0x80 >> x
                    masks.append(b)
            recs.append(rec)
    return {"gbc_tiles": g_tiles, "gbc_pal": g_pal, "dmg_tiles": d_tiles, "recs": recs,
            "pats": pats, "masks": bytes(masks), "var_names": var_names}


# --------------------------------------------------------------------------- reference frames
def msg_mask(assets, idx):
    """(8,160) bool mask of glyph pixels of message idx at GB x=16..143."""
    mask = np.zeros((8, 160), dtype=bool)
    glyphs = [tile_from_asset((A / "message_glyphs.bin").read_bytes()[i * 16:(i + 1) * 16]) for i in range(27)]
    c2t = {int(k): int(v) for k, v in assets.msg_doc["char_to_tile"].items()}
    codes = assets.msg_doc["lines"][f"msg{idx}"]["codes"]
    for i, c in enumerate(codes):
        t = decode_gb_tile(glyphs[c2t[c & 0x3F]])
        for y in range(8):
            for x in range(8):
                xx = 16 + 8 * i + x
                if t[y, x] and 0 <= xx < 160:
                    mask[y, xx] = True
    return mask


def build_source_rows(assets, tiles, dash, theme):
    """256 x 256 index picture: dashboard from the theme's base cells; horizon set = mesa 10."""
    src = np.zeros((256, 256), dtype=np.uint8)
    rows_road = unpack_rows((A / "road_rows.bin").read_bytes(), 204)
    src[32:236] = rows_road
    tg = dash["base_tiles"]["gbc"][theme]
    for ci in range(80):
        ty, tx = divmod(ci, 20)
        idx = decode_gb_tile(tg[ci * 16:(ci + 1) * 16])
        src[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8] = idx
    # horizon set mesa terrain 10 = set index 1
    s = tiles["sets"][1]
    tiles_b = s["tiles"]
    mp = s["map"]
    # decode pool tiles from map (tile ids T_POOL+local)
    for ti in range(3):
        for tx in range(32):
            local = mp[ti * 32 + tx] - T_POOL
            idx = decode_gb_tile(tiles_b[local * 16:(local + 1) * 16])
            src[(29 + ti) * 8:(29 + ti) * 8 + 8, tx * 8:tx * 8 + 8] = idx
    return src


def expected_frame(assets, meta, tiles, dash, msgs, kind, theme, state, msg_idx):
    """160x144 RGB frame the ROM must produce for this state/theme/message (no sprites)."""
    zp = bytes.fromhex(state["zp"]) if isinstance(state["zp"], str) else state["zp"]
    lms = state["lms"]
    table = R.table_from_state(zp, lms, meta)
    regs = R.row_regs(zp, lms, meta)
    src = build_source_rows(assets, tiles, dash, theme)
    out = np.zeros((144, 160, 3), dtype=np.uint8)
    pal = assets.pal555
    shade = assets.shade_day if theme == 0 else assets.shade_night
    gm = msg_mask(assets, msg_idx) if msg_idx is not None else None
    for row in range(144):
        if row < 112:
            if msg_idx is not None and row < 8:
                if kind == "gbc":
                    bg = word_rgb(assets.msg_words[0])
                    fg = word_rgb(assets.msg_words[1])
                else:
                    bg = DMG_SHADES[assets.msg_bg_shade]
                    fg = DMG_SHADES[assets.msg_fg_shade]
                out[row, :] = bg
                out[row][gm[row]] = fg
                continue
            mrow, scx = table[row]
            vals = src[mrow][(np.arange(160) + scx) & 255]
            if kind == "gbc":
                w = [pal[c >> 1] for c in regs[row]]
                for q in range(4):
                    out[row][vals == q] = word_rgb(w[q])
            else:
                sh = [shade[c >> 1] for c in regs[row]]
                for q in range(4):
                    out[row][vals == q] = DMG_SHADES[sh[q]]
        else:
            ci = (row - 112) // 8 * 20
            y8 = (row - 112) % 8
            for tx in range(20):
                cell = ci + tx
                if kind == "gbc":
                    t = dash["base_tiles"]["gbc"][theme][cell * 16:(cell + 1) * 16]
                    cols = [word_rgb(w) for w in assets.dash_pal[dash["base_pal"][theme][cell]]]
                else:
                    t = dash["base_tiles"]["dmg"][theme][cell * 16:(cell + 1) * 16]
                    cols = DMG_SHADES
                idx = decode_gb_tile(t)
                out[row, tx * 8:tx * 8 + 8] = [cols[int(v)] for v in idx[y8]]
    return out, table, regs


def pmg_rows(assets, state, name):
    st = assets.day_state if name == "day" else assets.night_state
    pmg, _ = core.pmg_mask(G, st)
    return pmg


def png_save(path, rgb):
    from PIL import Image
    Image.fromarray(rgb.astype(np.uint8)).save(path)


def png_load(path):
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)


def reference_state(assets, theme):
    """The state a test pokes: the recorded frame's ZP/LMS with the two mid-logic scratches repaired:
    the band table pointer ZP($09) matched to the displayed frame's $F5..$FB copy, and the road pair
    positions ZP($E5-2k) implied by the decoded per-line windows (the recorded bytes are clobbered
    scratch at DLI time for k >= 15).  Everything else is the recorded state byte for byte."""
    st = assets.day_state if theme == 0 else assets.night_state
    tname = "day" if theme == 0 else "night"
    zp = bytearray(st["m"][0:0x100])
    lms = int(st["lms"]) & 0xFFFF
    t1400 = assets.t1400
    f = bytes(zp[0xF5:0xFC])
    q = None
    for cand in range(256):
        if bytes(t1400[(cand + i) & 255] for i in range(7)) == f:
            q = cand
            break
    info = {"band_ptr_before": zp[0x09], "band_ptr_after": q, "F5_FB": list(f)}
    if q is not None:
        zp[0x09] = q
    nl = st["nl"]
    implied = {}
    for L in range(83, 185):
        if nl[L]["pix0"] == nl[70]["pix0"] + 192 * (L - 70):
            continue
        s = nl[L]["pix0"] + 16 + (192 * 20 if L in (101, 102) else 0)
        p = 192 * assets.canon[L] + 40 - s
        k = (L - 83) // 2
        if k in implied:
            assert implied[k] == p, f"pair {k} position inconsistent"
        implied[k] = p
    for k in range(51):
        if k in implied:
            if not (0 <= implied[k] <= 255):
                raise SystemExit(f"pair {k} implied position {implied[k]} out of range")
            zp[0xE5 - 2 * k] = implied[k]
    # validate: the state-only table equals the asset proof table (decoded windows + row allocation)
    meta = build_meta(assets)
    table = R.table_from_state(zp, lms, meta)
    proof = jload(A / f"proof_{tname}_lines.json")
    bad = []
    for row, e in enumerate(proof["lines"]):
        if (e["map_row"], e["scx"]) != table[row]:
            bad.append((row, e["map_row"], e["scx"], table[row]))
    if bad:
        raise SystemExit(f"{tname} reference state: table differs from proof lines: {bad[:8]}")
    return {"zp": bytes(zp).hex(), "lms": lms}, info


def make_refs(assets, meta, tiles, dash, msgs):
    REFS.mkdir(parents=True, exist_ok=True)
    cases = []
    for theme, tname in ((0, "day"), (1, "night")):
        st = assets.day_state if theme == 0 else assets.night_state
        state, rinfo = reference_state(assets, theme)
        print("reference state", tname, rinfo)
        pmg = pmg_rows(assets, state, tname)
        # pmg mask as 144 rows x 40 hex chars (bit x = 0x80 >> (x&7), MSB-first bytes)
        pmg_rows_hex = []
        for row in range(144):
            b = bytearray(20)
            for x in range(160):
                if pmg[row, x]:
                    b[x >> 3] |= 0x80 >> (x & 7)
            pmg_rows_hex.append(bytes(b).hex())
        for kind in ("gbc", "dmg"):
            for msg_idx, suffix in ((None, ""), (12, "_msg")):
                name = f"{kind}_{tname}{suffix}"
                frame, table, regs = expected_frame(assets, meta, tiles, dash, msgs, kind, theme, state, msg_idx)
                png_save(REFS / f"expected_{name}.png", frame)
                mock_path = ROOT / "shots" / "gb_mockups" / f"gb_{kind}_driving_{tname}{suffix.replace('_msg', '_message')}.png"
                if not mock_path.exists():
                    cases.append({"name": name, "kind": kind, "theme": theme, "msg": (255 if msg_idx is None else msg_idx),
                                  "state": state,
                                  "table": [[(int(r) - row) & 0xFF, int(s)] for row, (r, s) in enumerate(table)],
                                  "expected_png": f"expected_{name}.png", "mockup": None,
                                  "note": "no accepted mockup for this frame (night message)"})
                    continue
                mock = png_load(mock_path)
                # GBC colours are RGB555: the hardware (and Gearboy's RGB888 output) expands 5-bit
                # with bit replication, so compare the 5-bit codes (v >> 3) on GBC; DMG compares the
                # 4 shades exactly.
                if kind == "gbc":
                    diff = np.any((frame >> 3) != (mock >> 3), axis=2)
                else:
                    diff = np.any(frame != mock, axis=2)
                stats = {"mockup_file": str(mock_path.relative_to(ROOT)).replace("\\", "/"),
                         "total": int(diff.sum())}
                if suffix == "":
                    stats["outside_pmg"] = int((diff & ~pmg).sum())
                    stats["inside_pmg"] = int((diff & pmg).sum())
                else:
                    rows = np.arange(144)[:, None]
                    top = (rows < 8)
                    stats["top8_window"] = int((diff & top).sum())
                    stats["below_pmg_rows8_111"] = int((diff & (rows >= 8) & (rows < 112) & pmg).sum())
                    stats["below_nonpmg_rows8_111"] = int((diff & (rows >= 8) & (rows < 112) & ~pmg).sum())
                    stats["dashboard_112_143"] = int((diff & (rows >= 112)).sum())
                cases.append({"name": name, "kind": kind, "theme": theme, "msg": (255 if msg_idx is None else msg_idx),
                              "state": state,
                              "table": [[(int(r) - row) & 0xFF, int(s)] for row, (r, s) in enumerate(table)],
                              "expected_png": f"expected_{name}.png", "mockup": stats,
                              "pmg_rows": pmg_rows_hex})
    doc = {"generated_by": "tools/gb_render_gen.py", "cases": cases,
           "msg_names": [f"msg{i}" for i in range(14)],
           "symbols": {"tab_base": "_g_tab_base", "test_ctl": "_g_test_ctl", "theme": "_g_render_theme",
                       "msg_index": "_g_msg_index", "frame_counter": "_gb_frame_counter",
                       "is_cgb": "_g_render_is_cgb", "active_bank": "_g_active_bank",
                       "zp": "_g_zp", "hzlo": "_g_hzlo", "hzhi": "_g_hzhi",
                       "dash_active": "_g_dash_active", "ctr": "_g_test_ctr"}}
    (REFS / "frames.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return cases


# --------------------------------------------------------------------------- C emission
class Bank:
    """One banked data file: #pragma bank N + arrays, kept under ~15.5 KB."""

    def __init__(self, bank, header_name):
        self.bank = bank
        self.header = header_name
        self.parts = []
        self.size = 0
        self.names = []

    def add(self, code, size, name=None):
        if self.size + size > 15500:
            return False
        self.parts.append(code)
        self.size += size
        if name:
            self.names.append(name)
        return True

    def text(self, hdr):
        return (f"/* generated by tools/gb_render_gen.py -- do not edit */\n#pragma bank {self.bank}\n"
                f'#include "{self.header}"\n' + "\n".join(self.parts) + "\n")


def split_array_decls():
    return []


def write_c(assets, meta, tiles, dash, msgs, dyn):
    GEN.mkdir(parents=True, exist_ok=True)
    H = "gb_render_data.h"
    # ---- banked files (data upload + dynamic dashboard) --------------------------------
    banks = []
    next_bank = 1

    def new_bank():
        nonlocal next_bank
        b = Bank(next_bank, H)
        banks.append(b)
        next_bank += 1
        return b

    bank_of = {}

    def put(name, code, size_bytes, hsize=0):
        """Place a whole array in the current/new bank (arrays are not split)."""
        nonlocal cur
        if cur is None or cur.size + size_bytes > 15500:
            cur = new_bank()
        assert cur.add(code, size_bytes, name)
        bank_of[name] = cur.bank
        return cur.bank

    cur = None
    # static upload group: tiles, fixed map, initial maps, dash base, glyphs, message rows
    put("gb_fixed_tiles", emit_u8("gb_fixed_tiles", list(tiles["fixed_tiles"]), 16, True), len(tiles["fixed_tiles"]))
    put("gb_fixed_map", emit_u8("gb_fixed_map", list(tiles["fixed_map"]), 32), len(tiles["fixed_map"]))
    # full initial BG map + attr (mesa terrain $0A = set index 1)
    s1 = tiles["sets"][1]
    full_map = bytearray(1024)
    for ty in range(4):
        for tx in range(20):
            full_map[ty * 32 + tx] = T_DASH + ty * 20 + tx
    for i in range(25):
        full_map[(4 + i) * 32:(4 + i + 1) * 32] = tiles["fixed_map"][i * 32:(i + 1) * 32]
    full_map[29 * 32:32 * 32] = s1["map"]
    full_attr = bytearray(1024)
    for ty in range(4):
        for tx in range(20):
            full_attr[ty * 32 + tx] = dash["base_pal"][0][ty * 20 + tx] + PAL_TEXT
    for ty in range(4, 29):
        for tx in range(32):
            full_attr[ty * 32 + tx] = PAL_ROAD
    for tx in range(32):
        full_attr[29 * 32 + tx] = PAL_ROAD
        full_attr[30 * 32 + tx] = PAL_HZ
        full_attr[31 * 32 + tx] = PAL_HZ
    put("gb_init_map", emit_u8("gb_init_map", list(full_map), 32), 1024)
    put("gb_init_attr", emit_u8("gb_init_attr", list(full_attr), 32), 1024)
    # window map row + attr (row 0): cols 2..17 are message cells written at runtime; row 0 attr = palette 5
    win_map = bytearray(32)
    win_attr = bytearray(32)
    for tx in range(32):
        win_attr[tx] = PAL_MSG
    put("gb_win_map_row0", emit_u8("gb_win_map_row0", list(win_map), 32), 32)
    put("gb_win_attr_row0", emit_u8("gb_win_attr_row0", list(win_attr), 32), 32)
    put("gb_dash_base_gbc", emit_u8("gb_dash_base_gbc", list(dash["base_tiles"]["gbc"][0] + dash["base_tiles"]["gbc"][1]), 16, True),
        len(dash["base_tiles"]["gbc"][0]) * 2)
    put("gb_dash_base_dmg", emit_u8("gb_dash_base_dmg", list(dash["base_tiles"]["dmg"][0] + dash["base_tiles"]["dmg"][1]), 16, True),
        len(dash["base_tiles"]["dmg"][0]) * 2)
    put("gb_dash_base_pal", emit_u8("gb_dash_base_pal", list(dash["base_pal"][0] + dash["base_pal"][1]), 80), 160)
    put("gb_dash_base_pid", emit_u16("gb_dash_base_pid", list(dash["base_pid"][0]) + list(dash["base_pid"][1])), 320)
    put("gb_glyph_tiles", emit_u8("gb_glyph_tiles", list(msgs["glyph_tiles"]), 16, True), len(msgs["glyph_tiles"]))
    msg_flat = []
    for row in msgs["rows"]:
        msg_flat.extend(row)
    put("gb_msg_rows", emit_u8("gb_msg_rows", msg_flat, 16), len(msg_flat))
    # horizon sets: one bank chunk per group (mesa, skyline 0..11, skyline 12..24)
    pool_chunks = []
    groups = [tiles["sets"][0:6], tiles["sets"][6:18], tiles["sets"][18:31]]
    for gi, grp in enumerate(groups):
        bank = new_bank()
        cur = bank
        for s in grp:
            nm = f"gb_pool_tiles_{s['kind']}_{s['key']}"
            code = emit_u8(nm, list(s["tiles"]), 16, True)
            assert cur.add(code, len(s["tiles"]), nm), "pool tile array too big for one bank"
            bank_of[nm] = bank.bank
            pool_chunks.append((s["kind"], s["key"], nm, len(s["tiles"]) // 16, bank.bank))
        # pooled map arrays for this group
        flat = bytearray()
        for s in grp:
            flat.extend(s["map"])
        nm = f"gb_pool_maps_{gi}"
        code = emit_u8(nm, list(flat), 32)
        assert cur.add(code, len(flat), nm)
        bank_of[nm] = bank.bank
    # ---- dynamic dashboard banks --------------------------------------------------------
    bank = new_bank()
    cur = bank
    put("gb_dyn_gbc_tiles", emit_u8("gb_dyn_gbc_tiles", list(dyn["gbc_tiles"]), 16, True), len(dyn["gbc_tiles"]))
    put("gb_dyn_gbc_pal", emit_u8("gb_dyn_gbc_pal", list(dyn["gbc_pal"]), 32), len(dyn["gbc_pal"]))
    put("gb_dyn_dmg_tiles", emit_u8("gb_dyn_dmg_tiles", list(dyn["dmg_tiles"]), 16, True), len(dyn["dmg_tiles"]))
    # records etc. (fits in whatever bank has room; put into the last dynamic bank)
    nrec = len(dyn["recs"])
    rec = {k: [] for k in ("cell", "var", "count", "pats_off", "mask_off")}
    for r in dyn["recs"]:
        for k in rec:
            rec[k].append(r[k])
    extra = [emit_u8("gb_dyn_rec_cell", rec["cell"], 32), emit_u8("gb_dyn_rec_var", rec["var"], 32),
             emit_u8("gb_dyn_rec_count", rec["count"], 32),
             emit_u16("gb_dyn_rec_pats_off", rec["pats_off"]), emit_u16("gb_dyn_rec_mask_off", rec["mask_off"]),
             emit_u16("gb_dyn_pats", dyn["pats"]), emit_u8("gb_dyn_masks", list(dyn["masks"]), 16)]
    extra_size = sum(len(x) * 6 for x in extra)
    if cur.size + extra_size > 15500:
        cur = new_bank()
    for nm, code in zip(("gb_dyn_rec_cell", "gb_dyn_rec_var", "gb_dyn_rec_count", "gb_dyn_rec_pats_off",
                         "gb_dyn_rec_mask_off", "gb_dyn_pats", "gb_dyn_masks"), extra):
        cur.add(code, len(code), nm)
        bank_of[nm] = cur.bank
    # ---- header -------------------------------------------------------------------------
    h = ["/* generated by tools/gb_render_gen.py -- do not edit */", "#ifndef GB_RENDER_DATA_H",
         "#define GB_RENDER_DATA_H", "#include <stdint.h>", "",
         "#define GB_TILE_BLANK 0u", f"#define GB_TILE_FIXED {T_FIXED}u", f"#define GB_TILE_POOL {T_POOL}u",
         f"#define GB_TILE_DASH {T_DASH}u", f"#define GB_TILE_GLYPH {T_GLYPH}u",
         "#define GB_PAL_HZ 0u", "#define GB_PAL_ROAD 1u", "#define GB_PAL_TEXT 2u", "#define GB_PAL_YELLOW 3u",
         "#define GB_PAL_RED 4u", "#define GB_PAL_MSG 5u",
         f"#define GB_MSG_COUNT 16u", f"#define GB_MSG_ROW_COUNT {len(msgs['rows'])}u", f"#define GB_DYN_RECORDS {nrec}u", f"#define GB_DYN_PATTERNS {assets.n_pat}u",
         "#define GB_HZ_SETS 31u", "",
         "/* bank of gb_render_data.c (fixed tables + gb_pool_desc; read banked from bank 0) */",
         "#define GB_RENDER_DATA_BANK 14u", "",
         "#ifdef __SDCC",
         "typedef struct { uint8_t count; uint8_t bank; const uint8_t *tiles; const uint8_t *map; } gb_pool_desc_t;",
         "extern const gb_pool_desc_t gb_pool_desc[31];",
         "#endif", "", "/* fixed data (bank 0) */"]
    fixed = []
    # fixed tables
    assert max(meta["road"]["ka"]) <= 255 and max(meta["road"]["kb"]) <= 255
    assert all(v == 0xFF for v in meta["road"]["rowb"][14:]), "rowB only for road lines 83..96 (li 0..13)"
    assert max(kmax - kmin + 1 for kmin, kmax in zip(meta["hz"]["kmin"], meta["hz"]["kmax"])) <= 20
    fixed.append(emit_u8("gb_r_road_ka", meta["road"]["ka"], 32))
    fixed.append(emit_u8("gb_r_road_kb", meta["road"]["kb"], 32))
    # floor((hb*256)/192), hb*256 % 192 for hb = -21..22 (x = w0 - s0 range): avoids 16-bit div/mod
    dv = []
    for hb in range(-21, 23):
        q = (hb * 256) // 192
        dv += [q & 0xFF, hb * 256 - 192 * q]
    fixed.append(emit_u8("gb_r_div192", dv, 16))
    fixed.append(emit_u8("gb_r_road_rowa", meta["road"]["rowa"], 32))
    fixed.append(emit_u8("gb_r_road_rowb", meta["road"]["rowb"], 32))
    fixed.append(emit_u16("gb_r_hz_s0", meta["hz"]["s0"]))
    fixed.append(emit_u8("gb_r_hz_kmin", [v & 0xFF for v in meta["hz"]["kmin"]], 32))
    fixed.append(emit_u8("gb_r_hz_kmax", [v & 0xFF for v in meta["hz"]["kmax"]], 32))
    fixed.append(emit_u8("gb_r_hz_blank", meta["hz"]["blank"], 32))
    fixed.append(emit_u8("gb_r_hz_slots", [v for row in meta["hz"]["slots"] for v in row], 20))
    fixed.append(emit_u8("gb_r_mark_on", [v for row in meta["mark_on"] for v in row], 44))
    fixed.append(emit_u16("gb_r_atari555", meta["pal555"]))
    fixed.append(emit_u8("gb_r_shade", meta["shade"][0] + meta["shade"][1], 32))
    fixed.append(emit_u16("gb_r_dash_pal", [w for p in meta["dash_pal"] for w in p]))
    fixed.append(emit_u16("gb_r_msg_pal", meta["msg_words"]))
    fixed.append(emit_u8("gb_r_msg_bgp", [meta["msg_bgp"]]))
    fixed.append(emit_u8("gb_r_vbi_t91e1", meta["vbi"]["t91e1"], 16, True))
    fixed.append(emit_u8("gb_r_vbi_t90e1", meta["vbi"]["t90e1"], 16, True))
    fixed.append(emit_u8("gb_r_vbi_city", meta["vbi"]["city"], 16, True))
    fixed.append(emit_u8("gb_r_vbi_t1400", meta["vbi"]["t1400"], 16, True))
    fixed.append(emit_u8("gb_r_blank_tile", [0] * 16, 16))
    # horizon-set descriptors (fixed table pointing into the banked pool arrays)
    desc = []
    for gi, grp in enumerate(groups):
        for i, s in enumerate(grp):
            nm = f"gb_pool_tiles_{s['kind']}_{s['key']}"
            desc.append(f"    {{{s['count']}, GB_RENDER_BANK_{nm.upper()}, {nm}, gb_pool_maps_{gi} + {96 * i}}},")
    fixed.append("#ifdef __SDCC\nconst gb_pool_desc_t gb_pool_desc[31] = {\n" + "\n".join(desc) + "\n};\n#endif")
    # declarations
    h.append("/* fixed data (bank 0) */")
    for decl in fixed_decls(meta, nrec):
        h.append(decl)
    h.append("/* banked data */")
    for b in banks:
        for nm in b.names:
            h.append(f"#define GB_RENDER_BANK_{nm.upper()} {b.bank}u")
    for s in tiles["sets"]:
        nm = f"gb_pool_tiles_{s['kind']}_{s['key']}"
        h.append(f"extern const uint8_t {nm}[{len(s['tiles'])}];")
    for gi, grp in enumerate(groups):
        h.append(f"extern const uint8_t gb_pool_maps_{gi}[{96 * len(grp)}];")
    h.append(f"extern const uint8_t gb_fixed_tiles[{len(tiles['fixed_tiles'])}];")
    h.append(f"extern const uint8_t gb_fixed_map[{len(tiles['fixed_map'])}];")
    h.append("extern const uint8_t gb_init_map[1024];")
    h.append("extern const uint8_t gb_init_attr[1024];")
    h.append("extern const uint8_t gb_win_map_row0[32];")
    h.append("extern const uint8_t gb_win_attr_row0[32];")
    h.append("extern const uint8_t gb_dash_base_gbc[2560];")
    h.append("extern const uint8_t gb_dash_base_dmg[2560];")
    h.append("extern const uint8_t gb_dash_base_pal[160];")
    h.append("extern const uint16_t gb_dash_base_pid[160];")
    h.append(f"extern const uint8_t gb_glyph_tiles[{len(msgs['glyph_tiles'])}];")
    h.append(f"extern const uint8_t gb_msg_rows[{len(msg_flat)}];")
    h.append(f"extern const uint8_t gb_dyn_gbc_tiles[{len(dyn['gbc_tiles'])}];")
    h.append(f"extern const uint8_t gb_dyn_gbc_pal[{len(dyn['gbc_pal'])}];")
    h.append(f"extern const uint8_t gb_dyn_dmg_tiles[{len(dyn['dmg_tiles'])}];")
    h.append(f"extern const uint8_t gb_dyn_rec_cell[{nrec}];")
    h.append(f"extern const uint8_t gb_dyn_rec_var[{nrec}];")
    h.append(f"extern const uint8_t gb_dyn_rec_count[{nrec}];")
    h.append("extern const uint16_t gb_dyn_rec_pats_off[%d];" % nrec)
    h.append("extern const uint16_t gb_dyn_rec_mask_off[%d];" % nrec)
    h.append("extern const uint16_t gb_dyn_pats[%d];" % len(dyn["pats"]))
    h.append(f"extern const uint8_t gb_dyn_masks[{len(dyn['masks'])}];")
    h.append("#endif")
    (GEN / H).write_text("\n".join(h) + "\n", encoding="utf-8")
    c = ["/* generated by tools/gb_render_gen.py -- do not edit */", f'#include "{H}"', ""] + fixed
    (GEN / "gb_render_data.c").write_text("\n".join(c[:1] + ["#pragma bank 14"] + c[1:]) + "\n", encoding="utf-8")
    for b in banks:
        (GEN / f"gb_render_b{b.bank}.c").write_text(b.text(H), encoding="utf-8")
    return bank_of, banks


def fixed_decls(meta, nrec):
    return [
        "extern const uint8_t gb_r_road_ka[102];", "extern const uint8_t gb_r_road_kb[102];",
        "extern const uint8_t gb_r_div192[88];",
        "extern const uint8_t gb_r_road_rowa[102];", "extern const uint8_t gb_r_road_rowb[102];",
        "extern const uint16_t gb_r_hz_s0[31];", "extern const uint8_t gb_r_hz_kmin[31];",
        "extern const uint8_t gb_r_hz_kmax[31];", "extern const uint8_t gb_r_hz_blank[31];",
        "extern const uint8_t gb_r_hz_slots[620];", "extern const uint8_t gb_r_mark_on[704];",
        "extern const uint16_t gb_r_atari555[128];", "extern const uint8_t gb_r_shade[256];",
        "extern const uint16_t gb_r_dash_pal[12];", "extern const uint16_t gb_r_msg_pal[4];",
        "extern const uint8_t gb_r_msg_bgp[1];", "extern const uint8_t gb_r_vbi_t91e1[72];",
        "extern const uint8_t gb_r_vbi_t90e1[45];", "extern const uint8_t gb_r_vbi_city[150];",
        "extern const uint8_t gb_r_vbi_t1400[256];", "extern const uint8_t gb_r_blank_tile[16];",
        "extern const uint8_t gb_r_mark_on[704];",
    ]


# --------------------------------------------------------------------------- trace validation
def validate_against_traces(assets, meta):
    """Validate the state-only rules against the road model decode + asset row allocation on all traces."""
    from collections import Counter
    stats = Counter()
    road = assets.road_doc
    hz = assets.hz_doc
    for name in G.TRACES:
        doc = G.rv.load(G.DATA / f"road_trace_{name}.json.gz")
        base = G.rv.base_memory(doc)
        for f in doc["frames"]:
            zg, zd, bm, nl, m = G.decode_frame(doc, base, f)
            lms = (m[0x0A0F] | (m[0x0A10] << 8)) & 0xFFFF
            zp = bytearray(zd)
            w0 = nl[70]["pix0"] + 16
            # horizon phase / set index from state
            sky = R.hz_phase(zp, lms)
            set_i = R.hz_set_index(zp, lms)
            ext = R.ext_count(zp, lms)
            info = hz["mesa" if not sky else "skyline"][str(zp[0x30] if not sky else zp[0x3D])]
            k0 = (w0 - info["s0"]) // 192
            d = (w0 - info["s0"]) - 192 * k0
            stats["frames"] += 1
            for L in range(73, 89):
                if L >= 83:
                    is_ext = nl[L]["pix0"] == nl[70]["pix0"] + 192 * (L - 70)
                    stats["ext_lines"] += 1
                    if is_ext != (L < 83 + ext):
                        stats["ext_bad"] += 1
                # selected row
                k = k0 + (L - 70)
                if info["kmin"] <= k <= info["kmax"] and info["slots"][k - info["kmin"]] is not None:
                    slot = info["slots"][k - info["kmin"]]
                else:
                    slot = info["blank_slot"]
                stats["hz_lines"] += 1
                if not (0 <= slot <= 19):
                    stats["hz_bad"] += 1
            # road lines: reference windows from decode; state-implied p for every pair
            for L in range(83, 185):
                if nl[L]["pix0"] == nl[70]["pix0"] + 192 * (L - 70):
                    continue
                s_ref = nl[L]["pix0"] + 16 + (192 * 20 if L in (101, 102) else 0)
                k = (L - 83) // 2
                linfo = road["lines"][str(L)]
                ents = linfo["rows"]
                ent = ents[0] if len(ents) == 1 or s_ref <= ents[0]["base"] + 96 else ents[1]
                scx = s_ref - ent["base"]
                stats["road_lines"] += 1
                if not (0 <= scx <= 96):
                    stats["road_alloc_bad"] += 1
                # state-implied pair position: p = 192*CANON[L] + 40 - s_ref
                p_imp = 192 * assets.canon[L] + 40 - s_ref
                if not (0 <= p_imp <= 255):
                    stats["p_range_bad"] += 1
                # where the recorded ZP pair position is not clobbered scratch (k <= 14), it must equal p_imp
                if k <= 14 and zp[0xE5 - 2 * k] != p_imp:
                    stats["p_trace_bad"] += 1
                # horizon window formula from state
                w0f = (4 * (lms & 0x7FF) + 16 - (zp[0x07] & 7)) & 0xFFFF
                if w0f != w0:
                    stats["w0_bad"] += 1
    return dict(stats)


# --------------------------------------------------------------------------- main
def gen(no_refs=False):
    assets = Assets()
    meta = build_meta(assets)
    GEN.mkdir(parents=True, exist_ok=True)
    (GEN / "gb_render_meta.json").write_text(json.dumps(meta) + "\n", encoding="utf-8")
    stats = validate_against_traces(assets, meta)
    print("trace validation:", json.dumps(stats))
    bad = {k: v for k, v in stats.items() if k.endswith("_bad") and v}
    if bad:
        raise SystemExit(f"trace validation failed: {bad}")
    tiles = build_tiles(assets)
    print("fixed tiles", len(tiles["fixed_tiles"]) // 16, "pool sets", len(tiles["sets"]),
          "max pool tiles", max(s["count"] for s in tiles["sets"]))
    dash = build_dashboard(assets)
    msgs = build_messages(assets)
    dyn = build_dynamic(assets)
    print("dynamic dashboard: records", len(dyn["recs"]), "pats", len(dyn["pats"]))
    bank_of, banks = write_c(assets, meta, tiles, dash, msgs, dyn)
    print("banked files:", [(b.bank, b.size, len(b.parts)) for b in banks])
    (ROOT / "build" / "gb_render").mkdir(parents=True, exist_ok=True)
    (ROOT / "build" / "gb_render" / "bank_map.json").write_text(json.dumps(
        {"banks": {str(b.bank): b.names for b in banks}, "bank_of": bank_of}, indent=1) + "\n")
    if not no_refs:
        cases = make_refs(assets, meta, tiles, dash, msgs)
        for c in cases:
            print("ref", c["name"], "table", c["table"][0], "mockup", c["mockup"])
    return 0


def gen_refs_only():
    """Regenerate only the expected reference frames (build/gb_render/refs/) from assets/gb."""
    assets = Assets()
    meta = build_meta(assets)
    tiles = build_tiles(assets)
    dash = build_dashboard(assets)
    msgs = build_messages(assets)
    cases = make_refs(assets, meta, tiles, dash, msgs)
    for c in cases:
        print("ref", c["name"], "table", c["table"][0], "mockup", c["mockup"])
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-refs", action="store_true")
    ap.add_argument("--refs-only", action="store_true")
    args = ap.parse_args()
    if args.refs_only:
        raise SystemExit(gen_refs_only())
    raise SystemExit(gen(args.no_refs))
