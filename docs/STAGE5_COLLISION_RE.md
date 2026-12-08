# Stage 5 step 4: collisions - reverse engineering evidence

Written 2026-12-08. **[M]** = measured live (AltirraBridge, NTSC, real play unless "by poke"), **[S]** = static (listing /
original bytes in the host interpreter), **[E]** = estimate. Port spec: `STAGE5_COLLISION_FORMAT.md`.

```powershell
python -I tools/atari_collision_model.py check      # overlap model + decision model, 20 captures
python -I tools/atari_collision_model.py window     # frame offset and beam window evidence
python -I tools/atari_collision_model.py fuzz       # decision() / skid tick vs the original bytes
python -I tools/nes_coll_ref.py check               # NES reference vs the same captures
python -I tools/nes_coll_ref.py sweep               # NES reference vs pixel overlap, every shape / dy / dx
```

## 1. How the original works [S unless marked]

- GTIA collects collisions from `HITCLR` at `$8DCA` (DLI kernel, after 8 WSYNCs) until the reads: `$0F` = `P1PL` (`$8EC4`,
  forced to 0 when mode `$3E` bit 7 is set, `$8EC7`), `$10` = `M0PL | M3PL` (`$8ECF/$8ED2`), `HITCLR` again at `$8ED7`.
  Only these two stores write `$0F/$10`; they are read only at `$A319` / `$A340`.
- **Window [M]:** HITCLR executes on **beam line 79, cycle 8-9** (371 records); the `P1PL` read on **line 186, cycle
  64-66**, `M0PL` read at cycle 90-92 (one record each at line 184: a display whose DLI ran early, same result). It is the
  whole road band, not "13 rows". It does not matter where exactly: over all 20,571 frames the only non-blank PMG rows in
  lines 78-189 are **P0 171-175, 177-182 and P1 170-176, 178-180** (the car) and the missiles/P2/P3 on 86-185; every
  overlap seen is on **lines 170-182** (`window`: P1-P2/P1-P3 170-180, M0/M3-P0 171-182, M0/M3-P1 170-180). The
  horizon objects (P0 70-76, P1 71-77) are before HITCLR. Line 79 and 185-186 are blank for P0/P1.
- **Frame offset [M]:** the DLI of display `i` shows logic `i-1`'s PMG and registers; the logic of frame `i` (starts line
  189) reads that latch. `window`: predicting the latch of display i from display i gives **0 mismatches in 20,491**;
  from display i-1 / i+1: **372 / 372**, i-2 / i+2: **542 / 544**. In `re_coll_*` the `$0F/$10` at `$A319` equal the
  latch of the same record (`latch_at_A319_differs` = 0, section 3). So the NES inputs = the state the previous logic
  left = the state at the start of the next logic.
- **Objects:** P1 (car body, 3C 7E 42 42 81 81 FF 00 99 81 7E, lines 170-180) and P0 (overlay + wheels, lines 171-182),
  both double width at `$3F` (HPOSP0 = HPOSP1 = `$3F` at `$8DC4`, sizes `$11` at `$8DDA`). **P1 and P0 never overlap**
  (art and all wheel / line-172 variants are disjoint [S]; `$0F` bit 0 was 0 in every frame [M]). PRIOR `$11` and the
  5th-player bit do not change collisions. P2/P3 are the traffic cars and the police car (band 0 and 1 reach lines
  170-182); P2/P3 attributes `$97 $99 $9B` (night `$91 $93 $95`), hazard legs `$9D $9F`. M0..M3 are the **roadside object**
  (HPOSM3 = `$2D`, M2/M1/M0 = + k * `tab_9F54[SIZEM & 3]`), 17 rows from `_rs_dst`. **Rain and construction hazards are
  P2/P3** [M: rain `$0F` = 4/8/`$0C`, `$10` = 0 in 29 + 6 contact frames]. `$10` bit 0 uses only M0 and M3 (the two
  outer bit pairs of the missile byte, `$C3`) against P0.
- **`$21 = 0` is roadside type 0**, not a hazard: a `$10` bit-0 hit takes the "hazard" tail with Y = 1 (`$50`/`$40`, speed
  -4 per frame while >= `$10`).
- `$11` input_hold: written `#$10` at the leg start (`$BA3F`, `$A21A` sets 8 at warm start), 9 in `sub_7AC2`, 5 at the police
  release `$ACAB`; decremented at `$A288` (drive_input) **and** `$A33B`: 2 per frame. `$A9/$AA` are scratch bytes of the
  frame (speed copies `$A2ED/$A2EF`; `sub_8463` does not touch them [S]). `$AA` is the old speed: auto_gear when the new
  speed is lower (`$A398-$A39C`).
- Tables read from the ROM image: `tab_1066` `8F 50 92 50 50`, `tab_106B` `9F 40 82 40 40`, `tab_9320` `0B 0B 0C 0C 0D 0D 0E 0F
  0F 07 07 0D 18 ...` (index = old speed >> 4).

## 2. Models and what they are checked against

- `atari_collision_model.overlap()`: per beam line 79-186, colour-clock masks of P0-P3 and M0/M3 from the validated
  register model (`atari_sprite_model.dli_lines`) and the PMG bytes; all bits of `$0F` and `$10` compared.
- `decision()`: `$A319-$A39E`, with `skid_tick()` and `input_hold_pre()`. **`fuzz`: 100,000 random states vs the original
  bytes `$A319-$A39F` run in the interpreter, plus 65,536 (`$02`, `$69`) states for `$A5AD`: 0 mismatches** (all 12 decision
  paths hit, including police stop 1,868 times, roadside type != 0 9,000+ times).
- `nes_coll_ref.py` (spec section 4): reduced inputs, 960 table bytes; checked on every capture and exhaustively
  (`sweep`: 87,808 car cases + 338,688 roadside cases against a pixel overlap, 0 mismatches; this checks the tables
  against the PMG bytes, the live captures check the pixel rule itself against GTIA).

## 3. Captures and scoring [M]

Scoring terms: **byte-bad a/b = the number of frames whose model `$0F` / `$10` byte differs from the live byte** (not a
denominator). FP / FN count frames of `$0F != 0` or `$10 & 1` differing. **decision bad** = frames where `decision()` on
the zero page at `$A319` does not give the live `$69 $5F $1F $15 $11 $A9` and `$BDB6` at `$A39F`; **tick bad** = skid tick
mismatches; **hold bad** = `$11` at `$A319` not equal to `$11` - 1 (from `$A280` in all-stop captures, from the previous
frame's `$A39F` value in the others, with `5` after a police release).

Records: one display (DLI `$8D34`: `zd`, `pd` = PMG `$0B00-$0FFF`, `s9b` = `$9B5A-$9B60`, `s9f` = `$9F58/59`) + the logic
that follows. **Delta encoding:** only `zd pd s9b s9f z0 za zb zc` are stored `"="` when equal to the previous value of
the same key; `l` (latch), `in`, `bdb6`, `i`, `beam`, `sweep`, `pokes_after` are always literal. The loader carries
forward only those 8 keys and raises if a `"="` has nothing earlier (except the case below). In 10 of 11 `re_coll`
captures every record resolves; the carried values are also validated by the Atari frame counter `$02` of `zb`
increasing by 1 in every record of every capture (no discarded display in between), so no `"="` points at a discarded blob.
`re_sprites_*` use their own format (`zd zo po s9b s9f g0`, `pd` = `po`) and are read by `atari_sprite_model.records`;
their latch is `$0F/$10` in the next record's zero page (contiguous `$02` only).

**Scoring split:** *full* = all-stop capture (`--full`: latch read at `$8ED7`, `z0` at `$A280`, `zc` at `$A5BF`): the latch
at `$A319` is compared with the `$8ED7` latch (`latch_at_A319_differs`), `$11` with the `$A280` value, the skid tick
within the frame. Others = *fast* (stops `$8D34 $A319 $A39F`; latch = `$0F/$10` read at `$A319`; `$11` and the tick from the
previous record).

| capture | setup | frames | full | sweep | contact (`$0F` / `$10`) | FP / FN | byte-bad | decision / tick / hold bad |
|---|---|---|---|---|---|---|---|---|
| re_coll_traffic | default leg, radar off by poke `$17=1`, seek cars, fuel by poke | 1,600 | 1,600 | 0 | 14 (8 / 6) | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_rain | rain leg by map poke, seek | 900 | 0 | 0 | 29 (29 / 0) | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_construction | construction leg by map poke, seek | 600 | 0 | 0 | 93 (93 / 0) | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_police | default leg, natural, police policy (no radar came) | 1,600 | 0 | 0 | 6 (2 / 4) | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_police_stop | radar by poke (`$17=$81 $16=$10` at rec 430), `$16` poked once stopped | 900 | 0 | 0 | 2 (2 / 0) | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_roadside | roadside policy | 900 | 0 | 0 | 4 (4 / 0) | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_roadside2 | roadside policy, approach 6 | 900 | 0 | 0 | 0 | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_sweep_day | **by poke**: `$3F` set to obstacle x + random -22..+22 at the DLI, latch zeroed afterwards | 900 | 0 | 594 | 122 (92 / 30) | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_sweep_rain | same, rain leg | 400 | 0 | 137 | 38 (13 / 25) | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_sweep_terrain | same, leg 2 -> 3 (terrain `$0C`) | 500 | 0 | 359 | 65 (54 / 11) | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| re_coll_legstart | boot to START, fire 1 frame, `--full` | 80 | 80 | 0 | 0 | 0 / 0 | 0 / 0 | 0 / 0 / 0 |
| 9 x re_sprites_* (older, display only) | see `STAGE5_SPRITES_RE.md` | 11,291 | - | 0 | 202 + 78 | 0 / 0 | 0 / 0 | - |
| **total** | | **20,571** | 1,680 | 1,090 | **577** (499 / 78) | **0 / 0** | **0 / 0** | **0 / 0 / 0** |

(construction etc. contact counts include sprite captures: `re_sprites_construction` 178, `dense7` 10, `fog` 2, `rain` 6, `snow_night` 2,
`terrain0C` 2, `terrain9` 4.) `unexplained mismatches: 0`; no mismatch was excused as a half-done display (the counter
`mismatch_half_done` is 0). `$A9 = $AA = $5F` at `$A319` held in all 9,280 `re_coll` frames. Sweep frames also run the
decision with the latch zeroed (what the game saw). Values seen: `$0F` 00 / 04 / 08 / 0C (20,072 / 18 / 91 / 390),
`$10` 00 / 01 / 02 / 03 (20,485 / 9 / 8 / 69).

**The 80 `size_bytes_unknown` records (`re_coll_legstart`):** that run was made with the first version of the capture
script, which compared a blob with the last one *produced*; the first display (map, not driving) was discarded, so
`s9b` / `s9f` of all 80 kept records are `"="` against a value that was never saved. They are not guessed: the model
tries every value the two bytes can take (`$9B5A/B` in {0,`$55`}, `$9F58/59` in {0,`$55`}); all variants give the same
overlap (`unscored` = 0), and the NES reference gives the same hit for both `sizem` values (`sizem_matters` = 0). The run
has 0 contacts, as expected: `$11 = $10` (8 frames, `hold_nonzero_frames` 8 and the 2/frame countdown checked) and the
car is at the start. The capture script now compresses only kept records (the other 10 captures were not affected:
nothing was discarded after the first record, `$02` contiguous).

## 4. Consequences observed live [M]

- Traffic crash (radar off): `$5F = 1`, `$69 = $80|$90 | tab_9320[old speed >> 4]`, gear by auto_gear; skid runs 112 / 110 /
  100 frames until the tick ends it (`skid_longest`); no contact is evaluated while `$69 != 0` (`already_skidding` 8).
- Rain / construction obstacle: speed -4 per contact frame (`minus4` 46), `$69 = $92/$82` (rain) / `$50`, `$40` (other legs), reloaded every contact frame.
- Police: contact with radar on: first frame `$15 = $C0`, speed `$10`, `$BDB6 = $B8` (`police_stop`); second contact frame
  speed 0 (`police_held`); then the (ported) hold, the poked `$16`, release: `$15 = 0`, `$11 = 5` counted 4, 2 (rec 528-529) -> **`police_releases` 1, `hold` path 10 frames** (the 8 frames of `legstart` + 2).
- No crash art: the car's P0/P1 bytes change only by the wheel rule (`STAGE5_SPRITES_RE.md` 4); skid freezes the wheels.
- Crash and skid have no other screen effect found; the siren (`$BDB6`) is sound only.

## 5. Coverage gaps (measured facts)

1. **No live crash with a roadside object of type `$21 != 0`** (`$A329-$A335`, `$69 = $8F/$9F`): `path_roadside` is 0 in
   every capture. Only 2 live `roadside_type0` frames (traffic 1, police 1). Geometry of `$10` bit 0 is live-covered
   (78 frames, 30 + 25 + 11 of them by poke in the sweeps, all bits equal); the `$21 != 0` consequence is covered
   by the 100,000-state fuzz against the original bytes only.
2. Police stop, police held and release: **once each**, on one poked radar (`police_stop`); the natural police chase
   contact was not reached in this session (no radar in `re_coll_police`).
3. Traffic crash ($0F hit, $32 = 0, radar off, $69 = 0) isolated live **6 times** (path_crash 6: e_coll_traffic 3, e_coll_police 1, e_coll_roadside 2). The 	ab_9320 indexes and the $6D < 0 branch seen live are not enumerated; they are covered by the fuzz.
4. Hazard types 1 (condemned) and 3 (steering) were not driven (rain = 2, construction = 4 only); the tables are static.
5. Night legs: only `re_sprites_night` / `snow_night` (no collision of interest, 2 contacts).
6. The natural `$21 != 0` / police-hold timings, the fuel / pull-over bugs and the message display were not examined.

## 6. Open / uncertain

- Overrun displays (STAGE5_SPRITES_RE.md section 5): none of 20,571 frames needed an exemption; the check is in place.
- `$993A` blink: shown irrelevant to collisions by the generator assert (all rows equal with `$00` and `$C3`).
- Label proposals: `docs/stage5_collision_labels.json` (new file).
