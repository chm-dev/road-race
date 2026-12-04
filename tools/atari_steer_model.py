#!/usr/bin/env python3
"""Stage 1 leftover: per-frame steering model (steer_input $AADC) checked against a live trace.

Model (spec section 5i): s = min(speed, $58); a = s>>1 (>>1 again on snow, $77 bit6; = $0C while skidding,
$69 != 0); a = max(a, 8); dither D = tab_9273[frame_ctr & 15] (bit-reversed 0..15);
step $A8 = ((a>>1) + D) >> 4, curve push $AB = ((a>>3) + D) >> 4.
Lateral $29 per frame: stick left +$A8, right -$A8 (diagonals count, up/down ignored); while skidding the stick is
ignored and $69 bit4 picks +$A8 (set) or -$A8; in a near curve ($5E bit6) +$AB ($5E bit7) or -$AB. Nothing at
speed 0. Car x $3F = f($29) (car_x_from_lateral $B173), so +$29 = car left.

    python -I tools/atari_steer_model.py tests/data/re_steer.json     (trace from tools/atari_re_drive.py with
                                                                       --watch 02,5F,29,5E,69,77,3F,...,1B)
"""

from __future__ import annotations

import json
import sys

D = [0x0, 0x8, 0x4, 0xC, 0x2, 0xA, 0x6, 0xE, 0x1, 0x9, 0x5, 0xD, 0x3, 0xB, 0x7, 0xF]   # tab_9273


def lateral_step(speed: int, frame_ctr: int, curve: int, skid: int, snow: bool, stick: str) -> int:
    if speed == 0:
        return 0
    a = min(speed, 0x58) >> 1
    if snow:
        a >>= 1
    if skid:
        a = 0x0C
    a = max(a, 8)
    d = D[frame_ctr & 15]
    step, push = ((a >> 1) + d) >> 4, ((a >> 3) + d) >> 4
    dl = 0
    if skid:
        dl = step if skid & 0x10 else -step
    elif "left" in stick:
        dl = step
    elif "right" in stick:
        dl = -step
    if curve & 0x40:
        dl += push if curve & 0x80 else -push
    return dl


def main() -> int:
    d = json.load(open(sys.argv[1]))
    fr = d["frames"]
    ix = {int(w[1:], 16): i for i, w in enumerate(d["watch"])}
    g = lambda r, a: r["v"][ix[a]]  # noqa: E731
    bad = n = 0
    for p, r in zip(fr, fr[1:]):
        if not (0x39 <= g(r, 0x3F) <= 0xB7) or g(p, 0x1B):   # x clamp ($27 mask) and dead/pushing car skipped
            continue
        pred = lateral_step(g(r, 0x5F), g(r, 0x02), g(r, 0x5E), g(r, 0x69), bool(g(r, 0x77) & 0x40), r["in"])
        obs = (g(r, 0x29) - g(p, 0x29) + 128) % 256 - 128
        n += 1
        if pred != obs:
            bad += 1
            if bad <= 10:
                print(f"f{r['f']}: d$29 {obs} model {pred} ({r['in']}, speed {g(r, 0x5F):02X})")
    print(f"{sys.argv[1]}: {n} frames checked, {bad} mismatches")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
