"""Worst-case NMI cost while a D20 set uploads: every set, every 8-byte position, k = 0..6 dashboard stripes.
Runs _nmi_handler (vector -> _nmi_exit) of a built ROM in the host interpreter; + 514 for the OAM DMA stall.
usage: python -I tools/nes_nmi_worst.py roms/road_race.nes [units]   (units = SKY_UNITS patched in the host copy,
default as built). D28 (2026-12-05): with 8 units no case may end past line 260 (~2,270 cycles)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import host_speed as hs

rom = Path(sys.argv[1])
class _N: pass
nes = _N()
raw = rom.read_bytes(); nb = raw[4]; prg = raw[16:16 + nb * 0x4000]
nes.mem0 = bytearray(0x10000); nes.mem0[0x8000:0xC000] = prg[:0x4000]; nes.mem0[0xC000:] = prg[(nb - 1) * 0x4000:nb * 0x4000]
nes.sym = hs.noi(rom.with_suffix('.noi'))
S = nes.sym
units = int(sys.argv[2]) if len(sys.argv) > 2 else None
m0 = bytearray(nes.mem0)
nmi = m0[0xFFFA] | m0[0xFFFB] << 8
if units is not None:                      # patch lda #SKY_UNITS-SKY_MIN before jsr _ds_drain
    d = S["_ds_drain"]
    j = bytes(m0).find(bytes([0x20, d & 0xFF, d >> 8]), nmi)      # first jsr _ds_drain after the vector
    assert j > 2 and m0[j - 2] == 0xA9, "lda #imm before jsr _ds_drain not found"
    m0[j - 1] = units - 3
m0[S["__shadow_OAM_base"]] = 0             # DMA stall added as a constant
SENT = 0x07F0


def call(mem, pc, a=0, stop=None):
    cpu = hs.NesCpu(mem)
    cpu.sp = 0xFD
    r = SENT - 1
    cpu.push(r >> 8); cpu.push(r & 0xFF)
    cpu.a = a
    cpu.run(pc, {SENT} if stop is None else {stop}, limit=200000)
    return cpu.cycles, cpu.a


mm = bytearray(m0); mm[S['_ds_qh']] = 0; mm[S['_ds_qn']] = 0
print('calibration: idle NMI (no stripes, no upload)', call(mm, nmi, stop=S['_nmi_exit'])[0] + 514, '; 12 stripes', (lambda q: (q.__setitem__(S['_ds_qn'], 120), call(q, nmi, stop=S['_nmi_exit'])[0] + 514)[1])(bytearray(m0)))
nsets = 31
worst = (0, None)
hist = {}
for s in range(nsets):
    mem = bytearray(m0)
    call(mem, S["_sky_start"], s)
    pos = 0
    while mem[S["_sky_jobs"]]:
        for k in range(7):
            mm = bytearray(mem)
            mm[S["_ds_qh"]] = 0
            mm[S["_ds_qn"]] = 10 * k
            c, _ = call(mm, nmi, stop=S["_nmi_exit"])
            c += 514
            hist[c] = hist.get(c, 0) + 1
            if c > worst[0]:
                worst = (c, (s, pos, k, mem[S["_sky_jobs"]]))
        call(mem, S["_sky_copy"], 1)
        pos += 8
over = sum(v for c, v in hist.items() if c > 2153)
print(f"{rom.name} SKY_UNITS={units or 'as built'}: worst NMI {worst[0]} cycles (set {worst[1][0]}, byte {worst[1][1]}, "
      f"{worst[1][2]} stripes, jobs {worst[1][3]}); cases > 2153: {over} of {sum(hist.values())}; past ~2270 (end of line 260): {sum(v for c, v in hist.items() if c > 2270)}; max>2200: "
      f"{sum(v for c, v in hist.items() if c > 2200)}")
