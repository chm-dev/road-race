# Stage 5 - odd-frame work order (OAM) and subsystem order: decision memo

Written 2026-12-04 for `HANDOFF.md` next step 5 ("Decide the odd-frame work order (OAM double buffer) first").
Doc only: nothing here was built or measured for this memo. **[M]** = measured (source given), **[E]** = estimate
or arithmetic done for this memo, **[S]** = static (from the listing). The user decides; section 4 asks the question.

## 1. The problem

**Frame shape now** (`src/main.c`): `rd_kernel` (window A idle -> sprite-0 hit line 59 -> band 63-177 -> dashboard
palettes on 178) -> `rd_frame` (window B: logic, `src/nes/road_live.s`) -> `rd_wait`. The NMI (`src/nes/nmi.s`) DMAs
the page in `__shadow_OAM_base` **every frame**, then palette, up to 12 dashboard stripes, scroll. The road has a
later deadline than the sprites: the kernel reads `_rd_jk` at line 59-177, so even logic may run past the NMI into
window A; the OAM must be complete **at the NMI (line 241)**, or the DMA copies a half-written page.

| quantity | value | source |
|---|---|---|
| logic, even frame (D26 build) | 7,446-8,165 **[M]** | `docs/FEASIBILITY.md` "M1 dashboard (D26)" |
| logic, odd frame | 2,864-5,934 **[M]** (dashboard frame `_ds_dash` 952-3,599) | same |
| NMI | 871 idle, up to 2,079 with 12 stripes, ends scanline 248-259 **[M]** | same |
| free at peak (minimum idle per frame) | 7,102 **[M]** (varies ~0.1k between runs) | same |
| frames whose logic crosses the NMI | ~232 of 3,023 **[M]** (D24 table: 238 of 3,031) | `HANDOFF.md`; "dashboard + L1" |
| window B = band end -> NMI (the odd-frame OAM deadline) | ~7.1k **[E]** (Stage 2 measured 7,182-7,188 before L1 added the 111-cycle kernel tail) | "Atari odd/even credits" finding 3; section 5 |
| Atari work still to port + VBI + DLI tail, peak (mean) | even 2,938 (2,547); **odd 5,603 (4,972)** **[M]** | "Atari odd/even credits", context table |
| of which on odd: Atari geometry pass `$AF85-$B07E` + object projection `$B07F-$B170` | 2.2-2.5k + 0.54-1.10k **[M]** | same, parity paragraph |
| credits (Atari work the NES never runs) | even 3,524-3,679, odd 5,843-5,993 **[M]** | same, credit table |
| OAM build, asm, design max (11 objects / 31 sprites) / observed (8 / 25) | 2,794-3,464 / 2,158-2,565 **[M]** | "extras budget" |
| collisions, asm, contact worst / typical | 1,059-1,968 / 134-145 **[M]** | same |

**Shortfall.** With the dashboard + L1 costs added, odd frames were projected **~-2.0k worst** (typical ~+0.5k)
("dashboard + L1" finding 1, D24 build, dashboard peak 4,065). D26 lowered the dashboard peak to 3,599 (-466) and
raised free-at-peak by ~0.2k, so the odd worst case is now **about -1.5k [E]** (not re-derived by a run).
Even frames: ~+1.9k left at worst [M-based projection, same finding].

**The ordering problem.** Odd logic grows from ~1.9-5.9k to ~12-14k [E] once everything is ported ("credits" finding 3),
so odd frames will cross the NMI like even frames do. Built in that frame, the OAM needs, in order: NES odd logic 1.9k +
geometry pass 2.5k + projection 1.1k + OAM 3.5k = **~8.9k worst / ~7.4k mean [E]** against a **~7.1k [E]** window
(same finding). So either the OAM is double-buffered, the sprites lag a frame, or the odd work is cut or reordered
until the OAM build fits before the NMI.

## 2. Options

RAM now: **537 B free** at `$03E7-$05FF` (linker `_BSS` ends at `$03E6`: `roms/road_race.map` `s__BSS=$0301`,
`l__BSS=$E6`); stripe queue `$0600-$06EF` (absolute, `dash.s`); `$06F0-$06FF` free; test mailbox `$0700-$07FF`;
shadow OAM `$0200-$02FF` (`crt0.s` `_shadow_OAM`; `NES_RAM_MAP.md`). An OAM DMA page must be one whole aligned page.
Fixed bank: 823 B free below `_ROADTAB` (`HANDOFF.md`); new code can go to bank 0 (2,614 free), which is always mapped.

### (a) 256 B OAM double buffer
- **How:** the build writes the back page and, last, stores its page number in `__shadow_OAM_base` (1 byte, ZP). The
  NMI already DMAs whatever page that byte names (`nmi.s` step 1): **no NMI change**. If the NMI comes first, it
  DMAs the previous complete page.
- **RAM:** 256 B. Best place `$0500-$05FF` (the linker run stays contiguous: **281 B left [E]**, `build.ps1`'s RAM
  limit moves from `$0600` to `$0500`). `$0400` splits the free run; `$0700` needs the test mailbox moved.
- **Fixed bank:** a few tens of bytes for the flip [E]; the OAM builder itself is needed by every option.
- **Code changes beyond the flip:** sprite 0 (hit sprite, `road.c`) must be in both pages, or the line-59 hit fails
  on alternate pages; `dash.s` writes entries 1-3 (fuel marker, radar light) at absolute `$0204-$020F` every frame:
  they must go to the back page (indexed by the base) or be copied; `tests/nes_smoke.mjs` checks "OAM DMA page = $02".
  The back page holds data from two builds ago, so the build must write every slot (the spike builder already
  hides unused slots with an unrolled store run, "extras budget").
- **Latency:** 0 frames when the build finishes before the NMI; 1 frame (16.7 ms) when it does not. At full odd load
  it will usually not, so the delay changes with the load: possible 1-frame judder of cars against the road [E].
- **Faithfulness:** no tearing ever; same-frame as the Atari on light frames.
- **Risk:** low; the mechanism exists. RAM headroom drops to 281 B before the Stage 5 game state is added.

### (b) Single buffer, sprites always one frame late
- **How:** the OAM build runs only **after** the NMI (gated on `sys_time`, as `rd_wait` does), in window A, from the
  state the odd logic left; it must end before the next NMI (window A + the next frame's window B).
- **RAM:** 0. **Fixed bank:** ~10-20 B for the gate [E].
- **Latency:** always +1 frame against the Atari (logic of frame N shown in N+2 instead of N+1). Constant, so no judder.
- **Faithfulness:** cars, police car and roadside objects are drawn one frame behind the road and the player's
  steering (the player car x patch on even frames, "extras budget" finding 1, must use the same delay or the cars
  slide against each other). Collisions are computed in software from logic positions (GTIA semantics, "extras
  budget"), so the outcome is unchanged, but a hit can show one frame before the sprites touch on screen; on the
  Atari GTIA collides on the displayed pixels.
- **Risk:** low technically; the visual lag is the trade.

### (c) Reorder the odd frame so the OAM is built before the NMI
- **How:** odd logic order = pad/steer/curve/colours/horizon/`_ds_every` -> geometry pass -> projection -> **OAM**;
  everything else (rest of the Atari odd work, dashboard tail, collisions) after it, across the NMI.
- **RAM / fixed bank:** 0 / 0 beyond moving calls.
- **Fit:** ~8.9k worst / ~7.4k mean [E] vs ~7.1k [E]: **does not fit as is.** It fits only if the Atari odd geometry
  pass (2.2-2.5k [M]) can be dropped by reusing the even frame's segment slopes for the projection: ~6.6k worst [E],
  still tight. Whether that reuse is exact is Stage 5 RE of `$B07F` ("credits" finding 4: `$5E/$60/$6D` change every frame).
- **Latency / faithfulness:** 0 frames, same as the Atari. Bit-exactness of the projection must be proven on traces.
- **Risk:** high until the `$B07F` RE; then low or ruled out. A worst frame that overruns would tear (a guard could
  fall back to the previous page only with (a)'s second page).

### (d) Other knobs (combine with any of the above)
| knob | effect | cost / risk | source |
|---|---|---|---|
| message stripes per build 8 -> 4 | -0.6k at the odd peak | a new message (48 stripes) takes twice the builds to appear | "dashboard + L1" finding 1 |
| queue limit per build 24 -> 12 | ~-1.5k at the odd peak | needle + digits still fit; large updates spread over more frames | same |
| smaller queue in RAM (24 x 10 B -> 12 x 10 B) | frees ~120 B [E]; if the queue moves into the linker area, `$0600-$06FF` becomes a free aligned page for (a) with **~417 B left [E]** instead of 281 | queue is absolute in `dash.s`; constant change | `NES_RAM_MAP.md`, this memo |
| dashboard packet built after the NMI is drained by the next (even) NMI | moves the 1,242-cycle drain to the even frame (even +3.3k -> +2.1k in that projection) | already how the queue behaves | "credits" finding 3 |
| reuse even-frame slopes, drop the odd geometry pass | ~-2.3k on odd [E] | RE needed; exactness risk | "credits" finding 4 |
| collisions early-exit + bounding-box reject | peak only on contact frames | none (design) | "extras budget" finding 4 |
| **not an option:** dashboard frame on even (`DS_PARITY = $00`) | measured even logic up to 13,098, ending up to line 40 (hit at 59) | ruled out | "dashboard + L1", after the table |
| **not reopened:** needles as sprites, 30 Hz needles | D21 / D26 stand | - | `PORTING_PLAN.md` |

## 3. Proposed Stage 5 subsystem order

Each: RE -> Python model validated on an Altirra trace -> port (asm per D8 where hot) -> host check against the
model -> Mesen -> user playtest. **Must be asm** (C is 4-7x slower, "extras budget"): OAM build, collisions,
dashboard (already asm, `src/nes/dash.s`). Altirra: NTSC, real play, one trace at a time (`HANDOFF.md` facts).

| # | subsystem (spec) | why here | Altirra capture needed | port |
|---|---|---|---|---|
| 0 | **frame order decision** (this memo) + measuring hooks for odd-frame peaks | fixes where the OAM lives | - | - |
| 1 | speed / throttle / coast / brake / auto gear / off road (5e), rpm + gear for the dashboard | removes the A/B speed and rpm placeholders; everything else reads `$5F` | per frame `$5F $1E $1F $AC $25 $2A $19` with shifts, lugging, off-road, brake to 0, over-rev (existing `brake`, `cond_*`, `survey` replays) | asm carry-over |
| 2 | **traffic objects + projection** `$B07F-$B170`, odd geometry pass, spawn (`roadside_pick`, `$AD83` RANDOM -> D16 LFSR), traffic speed `$76` (5f) | answers whether (c) can fit (slope reuse); feeds OAM and collisions | per frame `$43-$49`, `$BA-$C7`, `$C2`, `$F5-$FB`, `$5E $60 $6D $61 $76`, and the segment slopes `$7D-$96` on both parities (`traffic` scenario of `atari_credits.py`) | asm carry-over |
| 3 | **OAM build** (asm), D22 priority, real car shapes/heights (confirms 8x16) | needs 2; first point where the chosen buffer scheme is built and the odd peak measured in Mesen | P2/P3 memory per band after `$B593`, SIZEP/HPOSP per band (DLI writes, as 7c), screenshots for render checks | new asm (spike `xa.s` as base) |
| 4 | **collisions** (asm): P1 outline vs P2/P3, M0/M3 vs P0, 13 rows | needs 2-3; GTIA reading is from the listing only | `$0F`/`$10` latched per frame + positions, contact with traffic, roadside, rain hazard (`re_rain_drive` setup) | asm |
| 5 | crash / skid `$69` (5i), roadside object missiles (`$B397`) | consequences of 4 | existing `re_steer_snow`, `re_rain_drive`; roadside crash frames | asm carry-over |
| 6 | fuel / engine / gas station (5a), police + radar (5f), timer/distance/arrival rest | police car is a traffic object (needs 2-4) | `police` and `pump` coverage scenarios, traced per frame | asm or C if cold |

After step 3 the odd-frame peak is measured for the first time with real work; if the chosen scheme does not hold,
the (d) knobs are applied there. City skyline (HANDOFF step 1) is a separate track; it adds NES code on the leg-start
frames, not counted above.

## 4. Decision needed from the user

> **Question:** Which odd-frame OAM scheme should Stage 5 build: (a) a 256-byte OAM double buffer,
> (b) one shadow OAM with sprites always one frame late, or (c) reorder the odd frame so the OAM is built before
> the NMI (possible only if the `$B07F` RE shows the odd geometry pass can be dropped)?
>
> - **(a)** no tearing, sprites on time when the frame is light, one frame late when it is heavy (the delay can
>   change frame to frame); costs 256 B RAM (281 B left, or ~417 B with a smaller stripe queue) and small code changes.
> - **(b)** no RAM; sprites always one frame behind the road and the logic (steady, but less faithful).
> - **(c)** most faithful (no delay, no RAM), but today's numbers say it does not fit (~8.9k worst vs ~7.1k);
>   decidable only after Stage 5 step 2.
> - **(d)** knobs (fewer message stripes per build, smaller queue limit) apply with any choice and cost update speed only.
>
> **Recommendation:** (a), placed at `$0500` (or at `$0600` if the queue shrinks), built with step 3; keep (c)
> open as an improvement if step 2 shows the slope reuse is exact, since the double buffer also protects (c)'s
> overrun frames. Trade-off: 256 B of RAM and a variable 0/1-frame sprite delay for never showing a torn OAM.
