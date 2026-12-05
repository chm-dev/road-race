"""Stage 5 step 3 (docs/STAGE5_SPRITES_RE.md section 3): distinct 8x16 sprite tiles per leg class at D15 1.5x (both colour-clock start parities), deduped by content."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_sprite_model as sm
IMG = bytearray(sm.IMAGE)
idx = json.loads((sm.ROOT / "assets/atari/extracted/sprites/index.json").read_text())


def nes_rows(rows_cc, par):
    """rows of per-colour-clock values -> rows of NES px (start clock parity par)."""
    out = []
    for cc in rows_cc:
        d = {}
        for k, v in enumerate(cc):
            c = k + par
            for x in range((c * 3) >> 1, ((c + 1) * 3) >> 1):
                d[x - ((par * 3) >> 1)] = v
        out.append([d.get(x, 0) for x in range(max(d) + 1)])
    return out


def tiles(rows_px):
    """trim blank rows/cols, cut into 8x16 tiles from the first content row/col; return set of tile tuples."""
    rows = [r for r in rows_px]
    while rows and not any(rows[0]): rows.pop(0)
    while rows and not any(rows[-1]): rows.pop()
    if not rows:
        return set()
    w = max(len(r) for r in rows)
    rows = [r + [0] * (w - len(r)) for r in rows]
    cols = [x for x in range(w) if any(r[x] for r in rows)]
    x0 = cols[0]
    out = set()
    for s in range(0, len(rows), 16):
        strip = rows[s:s + 16] + [[0] * w] * max(0, 16 - len(rows[s:s + 16]))
        for tx in range(x0, cols[-1] + 1, 8):
            t = tuple(tuple(r[tx + i] if tx + i < w else 0 for i in range(8)) for r in strip)
            if any(any(r) for r in t):
                out.add(t)
    return out


def bits(b, mult):
    return [v for i in range(8) for v in [b >> (7 - i) & 1] * mult]


def player(p0, p1):
    rows = []
    for a, b in zip(p0, p1):
        A, B = bits(a, 2), bits(b, 2)
        rows.append([1 if x else (2 if y else 0) for x, y in zip(A, B)])
    return rows


def traffic(pg, band, hi, lo, mem):
    mult = 2 if band < 2 and pg not in (0x97, 0x91) and pg < 0x9C or (band < 2 and pg >= 0x9C) else 1
    rows = []
    for o in range(hi, lo - 1, -1):
        A, B = bits(mem[pg * 256 + o], mult), bits(mem[(pg - 1) * 256 + o], mult)
        rows.append([1 if x else (2 if y else 0) for x, y in zip(A, B)])
    return rows


def roadside(t, a):
    src = IMG[0x86F1 + t] << 8 | IMG[0x87F8 + a]
    sz = IMG[0x10F6 + t] if a < 2 else 0
    mult = 2 if sz else 1
    rows = []
    for b in IMG[src:src + 17]:
        row = []
        for k in (3, 2, 1, 0):
            for bit in (1, 0):
                row += [1 if b >> (2 * k + bit) & 1 else 0] * mult
        rows.append(row)
    return rows


slices = {k: v for k, v in idx["traffic_slices_measured"].items()}


def tset(pages, mem_variants):
    s = set()
    for name, v in slices.items():
        pg = int(name[9:11], 16); band = int(name[-1])
        if pg not in pages:
            continue
        hi, lo = int(v["p2"][3:5], 16), int(v["p2"][-2:], 16)
        for mem in mem_variants:
            for par in (0, 1):
                s |= tiles(nes_rows(traffic(pg, band, hi, lo, mem), par))
    return s


def par_both(rows):
    return tiles(nes_rows(rows, 0)) | tiles(nes_rows(rows, 1))


blink = [bytearray(IMG), bytearray(IMG)]
blink[0][0x993A] = 0xC3; blink[1][0x993A] = 0x00
car = set()
p0, p1 = list(IMG[0x8CD9:0x8CD9 + 13]), list(IMG[0x8CCC:0x8CCC + 13])
for y in range(3):
    for r172 in (0x3C, 0xBD):
        q0 = list(p0); q0[2] = r172
        q0[10:13] = IMG[0x9400 | IMG[0x9626 + y]:(0x9400 | IMG[0x9626 + y]) + 3]
        car |= par_both(player(q0, p1))
cloud = set()
for mult in (2, 1):
    cloud |= par_both([bits(b, mult) for b in IMG[0x10E6:0x10E6 + 7]])


def rs(types):
    s = set()
    for t in types:
        for a in range(6):
            s |= par_both(roadside(t, a))
    return s


res = {}
for terr in (9, 0x0A, 0x0B, 0x0C):
    res[f"day terrain {terr:02X}"] = (tset({0x97, 0x99, 0x9B}, blink), car, rs({0, 1, 2, terr - 6}), cloud)
for terr in (0x0D, 0x0E, 0x0A):
    res[f"night/fog terrain {terr:02X}"] = (tset({0x91, 0x93, 0x95}, [IMG]), car, rs({1, 2, terr - 6}), cloud)
res["construction/steering ($9D)"] = (tset({0x9D}, [IMG]), car, rs({0, 1, 2, 4}), cloud)
res["rain/condemned ($9F)"] = (tset({0x9F}, [IMG]), car, rs({0, 1, 2, 5}), cloud)
for k, (t, c, r, cl) in res.items():
    tot = len(t | c | r | cl)
    print(f"{k}: traffic {len(t)}, car {len(c)}, roadside {len(r)}, cloud {len(cl)} -> total distinct {tot}")
# parity check for 2x shapes
p = {}
for name, v in slices.items():
    pg = int(name[9:11], 16); band = int(name[-1])
    hi, lo = int(v["p2"][3:5], 16), int(v["p2"][-2:], 16)
    a = tiles(nes_rows(traffic(pg, band, hi, lo, IMG), 0)); b = tiles(nes_rows(traffic(pg, band, hi, lo, IMG), 1))
    p[name] = a == b
print("parity-invariant slices:", sorted(k for k, v in p.items() if v))

