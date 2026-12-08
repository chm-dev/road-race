# Stage 5 step 4: collisions - port spec for the 6502 asm

Written 2026-12-08. Evidence: `docs/STAGE5_COLLISION_RE.md`. Byte-exact reference: `tools/nes_coll_ref.py`
(`hit_car`, `hit_roadside`, `coll_step`); tables: `tools/nes_coll_gen.py`. Nothing under `src/` was changed.
**[E]** = estimate, not measured.

```powershell
python -I tools/nes_coll_gen.py --out src/nes/gen     # the asm build's copy (960 B, area _CODE_5)
python -I tools/nes_coll_gen.py                       # the reference copy tests/data/coll_tab.s
python -I tools/nes_coll_ref.py sweep                 # reference vs pixel overlap, every shape / dy / dx
python -I tools/nes_coll_ref.py check                 # reference vs every captured live latch
```

## 1. What to add (four pieces)

| piece | where | Atari |
|---|---|---|
| A. `input_hold` first decrement: `if g_11 != 0: g_11 -= 1` | `road_live.s` `_rd_frame_begin`, next to the stick bits (`$CA`) | `$A288-$A28E` |
| B. `_coll` (overlap tests + decision), through a trampoline | `speed.s` at the comment `; A319-A39C collisions` (after `L_A317: stx g_25`, before `car_dead_check`) | `$A319-$A39E` + GTIA |
| C. skid tick | `speed.s` at label `L_A5AD` (every path of `car_dead_check` arrives there) | `$A5AD-$A5BD` |
| D. new file `coll.s` + generated `gen/coll_tab.s` | PRG bank 5 (`_CODE_5`); trampoline `_coll_call` in `_FIXHI` | - |

A and C, exactly:

```
        lda  g_11          ; A                          ; C   L_A5AD:
        beq  1$                                         lda  g_02
        dec  g_11                                       and  #7
1$:                                                     bne  3$
                                                        lda  g_69
                                                        and  #0x0F
                                                        bne  2$
                                                        sta  g_69          ; A = 0
                                                        beq  3$
                                                  2$:   dec  g_69
                                                  3$:
```

`input_hold` therefore falls by **2 per frame** while no new `$10` hit with `$21 = 0` occurs (piece A, then `$A33B`
inside `_coll`): leg start `#$10` = 8 frames of ignored car contact, police release `5` = 3 frames.

## 2. Call order and inputs

**Which frame:** the reference reads display `i`'s inputs (zero page at its DLI = the state logic `i-1` left) and its result is consumed by logic `i` (measured, RE section 1). On the NES that is the state at the start of the *current* logic frame, before anything changes it. With D32 (OAM one frame late) the sprites of logic `i-1` appear one display later than on the Atari, so a hit is decided in the logic frame that precedes the picture showing the touch by one frame; the outcome (which frames hit) is the Atari's.

`_coll` runs once per logic frame, both parities. It reads the state **the previous logic frame left** (that is what the
Atari's DLI latched). At the call point nothing of that state has been touched yet this frame (only pad, `g_02`, `g_2F`,
`_rd_porta`, `$CA`, `g_5A/5B`, `g_25`, `g_11`). **Do not move the call later**: `steer_input` / `_rd_car_x` /
`_rd_road_step` / `_pc_wheels` rewrite the inputs.

| input | meaning | written by |
|---|---|---|
| `g_3F` | car x | `_rd_car_x` |
| `g_43`, `g_44` | x of the car in band 0 / 1 | projection (odd) |
| `g_53`, `g_54` (`g_53+k`) | shape offset of band 0 / 1 = its vertical position | projection (odd) |
| `g_4C`, `g_4D` | attribute page of band 0 / 1 | object step / `_tr_hazard_attr` |
| `g_00` (< 4 = night pages), `g_32` | sky, hazard type | |
| `_rs_dst`, `g_2D`, `g_2E`, `g_21`, `g_9F58` | roadside object: first shape line, x, approach, type, double width | `_rs_place`, `_tr_roadside` |
| `_pc_wy`, `_pc_r172` | wheel pattern, line-172 variant of the player car | `_pc_wheels` |
| `g_69 g_11 g_32 g_17 g_15 g_6D g_5F`, `*0x7B` | decision inputs | |

Outputs: `g_5F`, `g_1F`, `g_69`, `g_15`, `g_11`, `g_BDB6`. For tests also store `_coll_0F` (0 / 1) and `_coll_10`
(0 / 1) in `_BSS`.

`_rs_dst` must be 0 after a leg restart. `_spr_upload` clears it in the `-ChrBank 1` build only: clear it in `_tr_leg`
too (the `-ChrBank 0` build has no `_spr_upload` clear).

## 3. Tables (960 B, all in bank 5)

**Canonical file: `src/nes/gen/coll_tab.s`**, written by `python -I tools/nes_coll_gen.py --out src/nes/gen` like the other `gen/*.s`; `tests/data/coll_tab.s` is the reference copy the Python tools read (`nes_coll_ref.Tables(dir)`). They are byte-identical by construction: the host test must compare the two files (hash) and fail on a difference. Sizes: `_coll_tr0_lo` 168, `_coll_tr0_w` 168, `_coll_tr1_lo` 144, `_coll_tr1_w` 144, `_coll_tr0_g` 8, `_coll_tr1_g` 8, `_coll_hg` 8, `_coll_rs_shape` 216, `_coll_car_col` 96 = **960**.

| symbol | bytes | content |
|---|---|---|
| `_coll_tr0_lo`, `_coll_tr0_w` | 168 + 168 | band 0: 8 groups x 21 vertical positions |
| `_coll_tr1_lo`, `_coll_tr1_w` | 144 + 144 | band 1: 8 groups x 18 positions |
| `_coll_tr0_g`, `_coll_tr1_g` | 8 + 8 | group -> record start (`G * 21`, `G * 18`) |
| `_coll_hg` | 8 | `g_32 & 7` -> hazard group (6 or 7), `$FF` = normal leg |
| `_coll_rs_shape` | 216 | `[type 9][approach 2][column 4]` x 3 bytes: bit i = row i of the 17-row missile shape |
| `_coll_car_col` | 96 | `[variant 6][car pixel 8]` x 2 bytes: bit r = player P0 line `170 + r` |

Group G (same numbering as the OAM build): 0-2 = day pages `$97 $99 $9B`, 3-5 = night `$91 $93 $95`, 6 = `$9D`, 7 = `$9F`.

## 4. Algorithm

### 4.1 `hit_car` (replaces `$0F != 0`)

```
for k = 0, 1:
    i = (g_53[k] - BASE[k]) & $FF            ; BASE = $29, $5B
    if i >= LEN[k]: next                     ; LEN = 21, 18
    if coll_hg[g_32 & 7] != $FF: G = it
    else: G = (((g_4C[k] - $97) & $FF) >> 1) & 3 ; if g_00 < 4: G += 3
    j = coll_tr{k}_g[G] + i
    w = coll_tr{k}_w[j] ; if w == $FF: next
    dx = (g_43[k] - g_3F) & $FF
    if ((dx - coll_tr{k}_lo[j]) & $FF) > (w & $7F): next
    if (w & $80) and dx == 0: next           ; shape with a hole in the middle
    return 1
return 0
```

An empty band (`g_43+k = 0`) needs no test of its own: `|dx|` is then at least 56.

### 4.2 `hit_roadside` (replaces `$10 & 1`); needed only when `g_69 = 0`

```
if _rs_dst < 155 or g_2E >= 2 or g_21 >= 9: return 0      ; far objects end above the car
dy = _rs_dst - 170                                         ; signed, -15 .. +9
m  = g_9F58 != 0 ? 2 : 1                                   ; colour clocks per missile bit
V  = _pc_wy * 2 + _pc_r172
for c = 0..3 with pos = 0, 1, 6, 7:                        ; the two outer bits of M3 and of M0
    h = (g_2D + pos * m - g_3F) & $FF                      ; car-relative colour clock
    rows = 0                                               ; 16 bit
    for d = 0 .. m-1:
        cc = (h + d) & $FF
        if cc < 16: rows |= coll_car_col[V*16 + (cc >> 1)*2]  (2 bytes)
    if rows == 0: next
    s = 3 bytes coll_rs_shape[(g_21*2 + g_2E)*12 + c*3]
    s = dy >= 0 ? s << dy : s >> -dy                       ; 24 bit, only the low 16 bits matter after the shift
    if s & rows: return 1
return 0
```

Allowed early reject (same result): return 0 unless `((g_2D - g_3F + 8*m - 1) & $FF) < 15 + 8*m`. **Recommended**: it
removes the long path on every frame where the object does not touch the car horizontally.
Shift advice: move whole bytes first when `|dy| >= 8`, then at most 7 single-bit shifts.

### 4.3 Decision (`$A319-$A39E`, carry over line by line)

`A9 = AA = g_5F` first. `X10 = (g_69 == 0) ? hit_roadside : 0`, `X0F = hit_car` (only needed if the `$11` gate is
passed). Then the original code: `docs/atari_disasm_a000_bfff.txt` `$A319-$A39C`, with `LDA $10` -> `X10`,
`LDA $0F` -> `X0F`. Model: `atari_collision_model.decision` (equal to the original bytes on 100,000 random states).

```
if X10 and g_69 == 0:
    if g_21 != 0:  A9 = 1 ; g_69 = ($7B bit7) ? $9F : $8F          ; then go on to the $11 gate
    else:          Y = 1 ; goto HIT                                ; type 0: skips the $11 gate and X0F
if g_11 != 0: g_11 -= 1 ; goto DONE
if not X0F: goto DONE
Y = g_32
HIT:
if Y == 0:                                   ; traffic
    if g_69 != 0: goto DONE
    if g_17 bit7:                            ; radar: any contact is the police stop (no object type test)
        if g_15 bit6: A = 0 ; goto STORE     ; already stopping: speed 0
        g_15 |= $C0 ; A9 = $10 ; g_BDB6 = $B8 ; goto DONE
    A9 = 1
else:                                        ; hazard leg object, or roadside type 0 (Y = 1)
    if A9 >= $10: A9 -= 4
t = (g_6D bit7) ? tab_106B[Y] : tab_1066[Y]
if Y == 0: t = (t & $F0) | tab_9320[g_5F >> 4]             ; g_5F = the OLD speed
g_69 = t
DONE:  A = A9
STORE: g_5F = A ; if A < AA: g_1F = gear_by_speed[A >> 4]   ; auto_gear $83A0
```

ROM bytes needed in bank 5 (31 B): `tab_1066` = `8F 50 92 50 50`, `tab_106B` = `9F 40 82 40 40`, `tab_9320[0-7]` =
`0B 0B 0C 0C 0D 0D 0E 0F`, `gear_by_speed $9283` = `0 1 2 2 3 3 3 3` + 8 zeros (index = speed >> 4, speed < `$80`).
`sp_auto_gear` in bank 0 cannot be called while bank 5 is mapped: keep a copy.

## 5. Placement, bytes, cycles

Free today (checked against `roms/road_race.map`): fixed bank 132 B (`_RODATA` ends `$EF7B`), `_FIXHI` 197, bank 0 99,
bank 4 1,289, bank 5 13,829, RAM 408, ZP 19 (build.ps1's figure, not re-derived).

| what | bytes [E] | budget |
|---|---|---|
| bank 5: tables | 960 (exact) | 13,829 |
| bank 5: `_coll` code + 31 B ROM bytes | ~350 | |
| `_FIXHI`: `_coll_call` (copy of `_rs_place_call`) | ~15 | 197 |
| bank 0: `jsr _coll_call` (3) + skid tick (~17) | ~20 | 99 |
| fixed bank: `input_hold` decrement | ~9 | 132 |
| RAM: `_coll_0F/_coll_10` + ~6 temps | ~8 | 408 |
| ZP: none new; `*0xA9`, `*0xAA` (Atari scratch, work area) as the original | 0 | 19 |

**Mechanism:** `jsr _coll_call` from bank 0; the trampoline sits in `_FIXHI`, stores `__current_bank = 5` **before** it
maps (the NMI skyline upload maps `__current_bank` back), calls `_coll`, then maps `0` back: the same code as
`_rs_place_call` (`roadside.s`). Like it, the bank write selects CHR bank 0, which is what the logic runs with.
`_coll` and its callees may use fixed-bank code and bank 5 only. The routine exists in both `-ChrBank` builds.
Add a `build.ps1` check as for `_rs_place` (entry in bank 5, trampoline in `_FIXHI`).

**Cycles per logic frame [E]:**

| case | cycles |
|---|---|
| trampoline | ~45 |
| `hit_car`, both bands | <= ~190 |
| `hit_roadside`: early reject / long path | ~30-60 / <= ~1,150 |
| decision incl. `auto_gear` | <= ~150 |
| pieces A + C | ~30 |
| **typical frame** | **~300** |
| **worst (near roadside object across the car, plus contact)** | **~1,550** |

**Slot: inside the logic at the Atari's own point (both parities).** Nothing is added to window B's odd OAM build
(3,827 of 3,900). Timing risk, by parity:

- **Even logic:** measured minimum 2,443 cycles to the line-59 hit; minus 1,550 leaves ~900 **[E on M]**.
- **Odd logic:** measured, it ends by line 11-22 in window A, then clouds + car (~1.2k): + 1,550 -> about line 45
  **[E on M]**. At the **design** worst of `STAGE5_OAM_DESIGN.md` (odd logic to ~line 45) there are only ~3 lines spare
  today **[E]**; a long-path roadside test in that frame would pass line 59 **[E]**. That coincidence (all odd maxima
  at once while the car touches a roadside object) has not been observed.
- The odd palette write also moves ~300 cycles later on typical frames (`pal_late_odd` may rise; it is 528 today).

**The asm agent must measure**: last scanline at the end of `_oam_after_wait` (< 59 on both parities, with the car
held on a near roadside object), `pal_late_even` = 0, `pal_late_odd` against 528. **Fallback if it fails (no behaviour
change):** replace the long path of `hit_roadside` with a precomputed `[type 9][approach 2][variant 6][dy 25]` table of
32-bit dx masks, ~10.8 KB in empty bank 6; whole routine then ~450 worst **[E]**. Not generated here.

A split ("overlap test after the previous logic, decision here") gives nothing: it is the same two frames' budget and
needs two more state bytes.

## 6. Consequences that become live with contact

| consequence | Atari | NES today | flag |
|---|---|---|---|
| speed / skid / police stop / gear | `$A319-$A39C` | missing | **must ship** (this spec) |
| `input_hold` countdown | `$A288`, `$A33B` | `g_11` is set (`traffic.s`: leg `#$10`, release 5) and never counted | **must ship**: otherwise the grace period is wrong |
| skid tick | `$A5AD` | missing (`speed.s` header) | **must ship**: else `g_69` never ends: no throttle, brake, shift ever |
| skid: forced sideways steering | `$AAFE`, `$AB1E-$AB26` | ported (`road_live.s` `L_AAFE`, `L_AB1C`) | done |
| skid: throttle / brake / shift skipped, no lug rpm | `$A743-$A761` | ported (`speed.s`) | done |
| skid: wheels frozen | `$B51E` | ported (`sprites.s` `_pc_wheels`) | done |
| police stop braking | `$A7B2` | ported (`speed.s` `L_A7B2`) | done |
| police hold, release (`$15 = 0`, `$17 = 1`, `$76 = $3A`, `$11 = 5`) | `$AC77-$ACB1` | ported (`traffic.s` `_tr_police_hold`) | done (live-tested here on the Atari) |
| police alongside | `$AD51` | ported (`traffic.s`) | done; independent of contact |
| spawn rules while stopped | `$AE50`, `$AEA3` | ported (`traffic.s`) | done |
| fuel not burned while the police car is out (`$17` bit6) | `$A92D` | ported (`dash.s`) | done |
| messages (RADAR WARNING, WHERE'S THE FIRE, OK WISE GUY) | VBI `msg_select $BEEA` | not ported (SELECT+up placeholder) | can wait: display only; without it a police stop is unexplained on screen |
| police siren (`g_BDB6`) | VBI `$BDB8` | variable written, unused | can wait (sound stage) |
| skid / crash sound | `$A743-$A776` | missing | can wait (sound stage) |
| crash art | none exists: the car art does not change on contact, only the wheels stop | - | nothing to do |
| gas-station entry reads `$69` | `$B3CA` | pump not ported | can wait (pump stage); until then the station object crashes the car like any roadside object, as on the Atari when entered wrongly |
| "pull-over at 120-140 mph", "fuel drains while stopped" (`BUGS&FEATS.md`) | - | - | can wait: not caused by contact; not examined here |

Test helper note: SELECT+B only toggles `$17` bit7. With radar on and ordinary traffic still on the road, **any** car
contact is then a police stop. That follows the original code; on the Atari the radar only starts on an empty road and
spawns nothing but the police car while it is on, so there it can only be the police car.

## 7. Test plan (`tests/host_coll.ps1` + `tools/host_coll.py`, like `host_oam_build`)

1. Run the built ROM's `_coll_call` in the host 6502 emulator; for each case set the inputs of section 2 and compare
   `g_5F g_1F g_69 g_15 g_11 g_BDB6 _coll_0F _coll_10` with `nes_coll_ref.coll_step`. (`_coll_10` is only defined
   when `g_69 = 0`, `_coll_0F` always: compute it even when the `$11` gate skips it, or mask it in the test.)
2. Inputs: (a) every display of `tests/data/re_coll_*` and `re_sprites_*` (use `nes_coll_ref.State` for `rs_dst`,
   wheel bytes); (b) >= 200,000 random states biased to the edges (`g_53/54` around the windows, `dx` -20..+20,
   `_rs_dst` 150-181, all types / widths / variants, `g_32` 0-4, `g_17`, `g_15`, `g_11`, `g_69`); (c) the case grid of
   `nes_coll_ref.py sweep`.
3. Record max cycles (including the trampoline) and check no write outside the listed bytes.
4. Skid tick and `input_hold`: all `g_02` x `g_69` values against `atari_collision_model.skid_tick`.
5. **Existing checks that this change touches:** `host_speed.ps1` compares `speed.s` with `atari_speed_model.py`, which
   has neither the collision call nor the tick: stub `_coll_call` there and add the tick to the model (or mask `$69`).
6. Mesen: smoke, `nes_oam_measure` (timing, section 5). Rain / construction legs cannot be reached in play: only the
   host differential covers their shapes (a test helper would be needed for a playtest).

## 8. Known differences from the Atari (none changes the validated frames)

- The Atari collides what was **displayed**. The NES computes from the logic state. If the Atari's logic overruns into
  the DLI (seen in 2 of 2,000 displays of `dense7`) its latch comes from a half-updated frame; the NES uses the
  finished state.
- Night pages: the NES uses `g_00` at the test, the Atari the value at the last odd shape copy. At the one dusk / dawn
  step the group can differ for up to two frames. Static; no captured frame shows it.
- The collision follows Atari geometry (colour clocks), not the NES picture (1.5x mapping, even-clock snap D35, one
  frame OAM delay D32, 9th-sprite drop D36): an edge touch can look 1-2 px off.
- The Atari's VBI blink byte `$993A` is in a collidable row but never changes a result (asserted by the generator).
