# Stage 5 step 2: live check of the traffic model on the "gap" paths (STAGE5_TRAFFIC_RE.md section 8)

Written 2026-12-05. Captures in Altirra (NTSC, one at a time), checker `tools/atari_traffic_capture.py` (imports
`tools/atari_traffic_model.py` unchanged). **Result: 0 mismatches on 15,000 sampled frames (5 captures) in every
check, after the checker's window reconstruction learned two writers outside the modelled code and took `$15` from
the input side (section 4); no bug in the model or in the hand transcription.** Every gap path of STAGE5_TRAFFIC_RE.md section 4 was hit live except **7
objects**: the most seen was 6.

Re-run (~50 s, no emulator):

```powershell
python -I tools/atari_traffic_capture.py            # all tests/data/re_traffic_*.json.gz; exit 1 on any mismatch
python -I tools/atari_traffic_capture.py tests/data/re_traffic_police.json.gz -v
```

## 1. Captures

All: `tools/atari_re_drive.py --sample-pc AF85 --policy auto --frames 3000`, watch = the whole zero page + `$ADD3
$ADD4` (hazard table pointer, a self-modified operand) + `$BDB6` (alongside write) + `$9F58 $9F59` (roadside SIZEM).
Watch list: `$w = ((0..255 | % { '{0:X2}' -f $_ }) -join ',') + ',ADD3,ADD4,9F58,9F59,BDB6'`.

| file | setup (after `wait:400,start:5,wait:420`) | autopilot | leg / state | what it reached |
|---|---|---|---|---|
| `re_traffic_fast_snow.json.gz` (A) | `poke:3C:1,poke:B3:8,joy:downright:10,wait:60,fire:5,wait:240` | `--vmax 0x58 --weave 20 --weave-period 90` | snow `$30=$0D`, `$3D=8`, `$76` `$3B`->`$40` (hour) | 32 shift-down, 12 far spawns; crashes every ~500 frames (the weave drives into cars) |
| `re_traffic_police.json.gz` (A2) | `fire:5,wait:240` | `--vmax 0x58` (no weave: the spec's weave run crashed before any radar, dropped) | default leg, `$76=$45` | radar f728, `$76=$1B` f742, police car spawn (far, `$68=$1E`) f1004, alongside + stop f1032, police car near spawn f1146, hold to release f1665 |
| `re_traffic_construction.json.gz` (B) | `poke:3C:12,poke:B3:90,joy:down:10,wait:60,fire:5,wait:240` | `--vmax 0x58 --avoid 16` | `$32=4`, `$3C=$12`->`$3D=$13` | 208 hazard spawns, table switch `$957C->$9586` f1232, `$9586->$9581` f1362 |
| `re_traffic_dense.json.gz` (C) | `fire:5,wait:240,poke:3D:C,poke:75:2A,poke:74:2` | `--vmax 0x58` | **by poke**: city_to LA (class 4), hour `$79=$0A` (+2): cap 6, `$76=$2C` | 55 far spawns, up to 5 objects |
| `re_traffic_dense7.json.gz` (D) | as C + `poke:3A:12` (130 miles from the city: `$34` bit7, cap +1 = 7) | `--vmax 0x78 --avoid 16` | **by poke**: cap 7, `$76=$2A`, speed up to `$6B` | 42 far spawns, up to **6** objects (3 odd frames) |

The setup is stored in each file (`setup`, `auto`). `--avoid N` / `--avoid-bands` are **new options of
`tools/atari_re_drive.py`** (default 0 = old behaviour): steer at least N colour clocks away from objects in bands
0-2. They were a convenience for B and D, not proven necessary (A2 reached the police without them; B and D still
crash now and then); kept so B and D can be replayed exactly. `atari_re_drive.py` also writes an `auto` key
(vmax/weave/avoid) into the output JSON. The check does not depend on any of this.

## 2. Method (what is compared)

Samples N-1 -> N (both at `$AF85`) are input/output; a pair is used only if `$02` is contiguous, the parities
alternate and neither is a tune frame (no pair was skipped). Static memory from the load image (band tables etc.
matched it on every road-trace frame). Per pair:

| check | input | compared with |
|---|---|---|
| `hand_emu` | `zg[N-1]` | hand `odd_pass` vs the original code `$AF85-$B1DF` in the interpreter, whole zero page but `$27` (PORTA) |
| `proj` (odd N-1) | hand `odd_pass(zg[N-1])` | `$43-$49 $53-$59 $62-$68` of `zg[N]` (even N: no shift/spawn, `$A8=0`) |
| `slopes`, `ptr09` (odd N-1) | same | `$7D-$96`, `$09` (after the tail's `DEC $09`) of `zg[N]` |
| `step` (every N) | `zg[N]`, with `$61 $76 $16 $17 $24 $09 $60 $00 $15 $62-$68 $4C-$52` from `zg[N-1]` advanced through the interpreter `$AF85-$B1DF` (+ `$B55B`, section 4), `$5E $6A` and `$ADD3/4 $BDB6` from N-1 | `$61 $76 $16 $17 $24 $C2 $FC $79 $62-$68 $4C-$52 $09 $15` + `$ADD3 $ADD4 $BDB6` of N |
| `roadside` (even N-1) | `zg[N-1]` | `$21 $22 $2C $6B $7B $20` (+ `$9F58/59` on a new object) of N |

RANDOM (unknown live): a step/roadside frame passes if some value (R, then R&3 for `sub_83EF` / the colour R)
reproduces every compared byte, as in STAGE5_TRAFFIC_RE.md section 4. Attribution: the hand model is searched
first; if it fails, the interpreter is searched on its own (hand-only failure = hand bug, both fail = input /
other writer). With the hand's matching R the interpreter must give the same bytes (`step_emu_same_r_bad`).
Because `$ADD3/$ADD4` are compared, a table switch only passes with an R >= `$FC`.

Differences from the road-trace check: there the output side was the DLI zero page; here it is the next `$AF85`,
so writers between the DLI and `$AF85` of frame N fall inside the window (two found, section 4).

## 3. Results

Mismatches (frames bad / frames checked); identical for hand and interpreter:

| capture | hand_emu | proj | slopes | ptr09 | step | roadside |
|---|---|---|---|---|---|---|
| A fast_snow | 0/2,999 | 0/1,499 | 0/1,499 | 0/1,499 | 0/2,999 | 0/1,500 |
| A2 police | 0/2,999 | 0/1,499 | 0/1,499 | 0/1,499 | 0/2,999 | 0/1,500 |
| B construction | 0/2,999 | 0/1,499 | 0/1,499 | 0/1,499 | 0/2,999 | 0/1,500 |
| C dense | 0/2,999 | 0/1,499 | 0/1,499 | 0/1,499 | 0/2,999 | 0/1,500 |
| D dense7 | 0/2,999 | 0/1,499 | 0/1,499 | 0/1,499 | 0/2,999 | 0/1,500 |

Gap paths, counted from live bytes (not from the R the search picked):

| path (RE section 4 gap) | live evidence | count |
|---|---|---|
| far spawn (player faster, band shift down) | odd N, `$FC` >= 0, `$61` borrow | 572 shift-downs (A 32, A2 127, B 208, C 112, D 93) |
| far spawn with an object | new `$68 != 0` after a shift-down, `$32 < 3` | **120** (A 12, A2 11, C 55, D 42) |
| bit4-clear type (non-lane object) | new `$68` with bit4 clear | **19** spawns (A 3, A2 1, C 6, D 9); projected on 2,010 odd frames (incl. B's hazard objects) |
| hazard spawn `$32 = 4` (band 6, table at `[$24]`) | | **208** (83 with an object) |
| hazard table switch (R >= `$FC`) | `$ADD3/4` changes | **2** (f1232, f1362 of B); a lower bound: a switch to the same table leaves `$ADD3/4` unchanged and is not distinguishable |
| 5 / 6 / 7 objects at an odd `$AF85` | count of non-zero `$62-$68` | 5: **85** frames (C 59, D 26); 6: **3** (D); 7: **0** |
| radar_trigger | `$17` bit7 rises, `$16=$FF` | **1** (A2 f728) |
| police car object | far spawn `$68=$1E` (A2 f1004); near spawn `$62=$1F` (A2 f1146: stopped player, traffic `$1B` faster, `$AE6B`) | 1 + 1; projected on 285 odd frames |
| police_alongside -> stop | shift-down with `$62&$FE = $1E`, `$15` bit7 set | **1** (A2 f1032, speed `$58`, `$BDB6=$B8`) |
| police_hold | `$15` bit7 and `$63 != 0` | **511** frames, release (`$17=1`, `$76=$3A`) at A2 f1665 |
| near spawn (as before) | shift-up with a new `$62` | 252 |

New roadside objects seen: types 0, 1, 2, 4, 7.

## 4. Findings (not model bugs)

1. **`$B55B-$B562`: on hazard legs `$4C-$52` are overwritten every odd frame.** After the projection, the shape code
   does `LDX $32 / BEQ / LDA tab_91C5,X / JSR sub_9227` (`sub_9227`: `STA $004C,Y` for Y = 6..0). `tab_91C5` =
   `$9C $9F $9F $9D $9D` for `$32 = 0..4`, so on condemned/rain legs all seven attributes are `$9F`, on
   steering/construction `$9D`, whatever `sub_83EF` wrote at the spawn. Capture B showed it as 208 step mismatches
   (`$52`: reconstructed `$9B/$97/$99`, live `$9D`) on exactly the even frames after a hazard spawn, failing for
   hand and interpreter alike (= input, not model). The checker now applies the rule when it advances an odd
   frame (`after_pass`); the step model itself is right (the spawn does write `$52` via `sub_83EF`; the odd frame's
   `$AF85` sample shows it). The road traces never saw it because their input side was the DLI zero page (after
   `$B55B`). **Port consequence:** with `$32 != 0` the projection's `$4C,Y != $97` test (-3 x offset, bands 0-1)
   always applies, and the shape attribute per band is the hazard constant. Spec 5d / `obj_attr` label: worth adding.
2. **`$AA56-$AA7A` sets `$20` bit7 (GAS sign due)** when the hi nibble of `dist_hi $3A` changes (`AND #$F0` / `CMP $A8` at `$AA56`; every 100 miles to go, not every 10,
   `BNE L_AA72`), early in the frame, i.e. inside the `$AF85 -> $AF85` window but outside the roadside step. Seen
   4 times (A 1, A2 2, B 1); the checker accepts exactly that case (`$20` = model `| $80` and `$3A & $F0` changed)
   and counts it.

3. **`$15` must come from the input side.** `run_all` in `atari_traffic_model.py` (`STEP_RESTORE`) takes `$15` from
   the output frame. Done that way here, exactly one frame fails: the police **release** (A2 f1665: output `$15 = 0`,
   so `police_hold` is skipped and `$17=1 / $76=$3A / $16=0` are not produced). The road traces had no police
   stop, so `run_all` never hit it. The capture checker restores `$15` (and compares it); `run_all` should do the
   same if a police trace is ever added (owner of that file).

**Sensitivity check (mutation):** with the old bit4-clear projection bug put back (the `a = 0` after `STA $A9` in
`_project` removed, scratch copy of the model), the live `proj` check fails on 55 / 52 / 1,257 / 36 / 183 odd
frames (A / A2 / B / C / D), and `hand_emu` on the same frames. So the bit4-clear path is now really checked live.

## 5. Open questions

- Proposed spec / label additions (not made here): `$B55B` hazard-leg `$4C-$52` overwrite (`sub_9227`,
  `tab_91C5`) for spec 5d and the `obj_attr` label; `$AA56-$AA7A` GAS-due rule (`$20` bit7 every 100 miles) for the
  `pump_flags_tbd` label; `run_all`'s `$15` (finding 3).

- **7 objects** not reached live (6 at most, 3 frames, with the cap at 7 by poke): the 7-object projection stays
  [S] (interpreter, 0 mismatches on random states). The spawn odds (`rng_hi` bit7: 1/2 per shift) make 7 rare; a
  longer run at a high speed difference is the way if wanted.
- The construction obstacles' look (`$4C = $9D` everywhere, types from the hazard tables) belongs to step 3 (shape
  copy `$B55B` on).
- C and D reach the dense paths **by poke** (`$3D`, `$75`, `$3A`); A2, A and B are natural legs (B and A by the
  coverage recipe's `$3C/$B3` map poke).
- The autopilot still crashes into cars (A every ~500 frames; B, D now and then), so far spawns are fewer than the
  speed difference allows; no effect on the checks.
