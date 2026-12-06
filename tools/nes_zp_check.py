"""nes_zp_check.py - zero-page operand check for the hand-written NES asm (src/nes/*.s, src/nes/gen/*.s).

A `*sym` operand forces direct-page addressing: the assembler keeps only the LOW byte of sym.  If sym is defined in
a non-zero-page area (_BSS, _CODE, ...) the access silently lands in the wrong zero-page byte.  Found 2026-12-06:
`oc_t` of sprites.s was in _BSS ($03A0) but used as `*oc_t` -> it wrote $A0:$A1 (the Atari road geometry sum) on
every car build and made the road drift / wrap in curves.

Exit 0 = clean, 1 = a violation (printed).  python -I tools/nes_zp_check.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZP_AREAS = {'_ZP', '_OSEG', 'GBDKOVR'}
AREA = re.compile(r'^\s*\.area\s+(\S+)')
DEF = re.compile(r'^([A-Za-z_][\w$.]*)::?\s')
EQU = re.compile(r'^([A-Za-z_]\w*)\s*(?:==|=)\s*(.+)')
OPER = re.compile(r'(?:^|[\s,(\[])\*([A-Za-z_][\w$.]*)')


def main():
    files = sorted((ROOT / 'src' / 'nes').glob('*.s')) + sorted((ROOT / 'src' / 'nes' / 'gen').glob('*.s'))
    bad = []
    for f in files:
        area, defs = '', {}
        lines = f.read_text(encoding='utf8', errors='replace').splitlines()
        for ln in lines:
            m = AREA.match(ln)
            if m:
                area = m.group(1)
                continue
            m = DEF.match(ln)
            if m and re.search(r'\.ds\b|\.db\b|\.dw\b|\.byte\b|\.word\b', ln):
                defs[m.group(1)] = area
        for no, ln in enumerate(lines, 1):
            code = ln.split(';')[0]
            for m in OPER.finditer(code):
                s = m.group(1)
                if s in defs and defs[s] not in ZP_AREAS:
                    bad.append(f'{f.relative_to(ROOT)}:{no}: *{s} is defined in {defs[s]} (not zero page): {ln.strip()}')
    if bad:
        print('FAIL nes_zp_check: *sym operand of a symbol outside the zero-page areas')
        print('\n'.join(bad[:30]))
        return 1
    print(f'PASS nes_zp_check ({len(files)} files)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
