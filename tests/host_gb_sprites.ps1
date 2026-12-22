<#
.SYNOPSIS
  GB/GBC driving sprite host check (no emulator): src/gb/game/sprites.c, roadside_place.c and collide.c
  against the validated Python sprite/placement/collision models and the Atari captures.

.DESCRIPTION
  python -I tools/gb_sprite_gen.py --check   spr_tiles.h/spr_data.h and spr_pool.c/spr_gfx.c/spr_coll.c are
                                             current (the old spr_tiles.c/spr_data.c are rejected as obsolete)
  python -I tools/gb_host_sprites.py         compiles tests/host_gb/host_sprites.c + the C modules with
                                             zig cc and runs
    * every display of the 9 re_sprites_* and 11 re_coll_* captures: OAM/palette/OBP reference (positions,
      shapes, palette allocation, blink, set selection), collision latches vs the live $0F/$10 bytes, wheel
      state pairs, roadside placement on even frames (mirrors $B30F-$B3C8 + pump entry $B3CA);
    * seeded random states for all five groups (wheels incl. brake, placement, collision, OAM, set selection);
    * the OAM reference is additionally validated at the pixel level against the Atari PMG display of the same
      capture state (20,451 displays, 160x112 window, GB 10-sprites/line and clip dummies, allowed left-edge
      whole-column culls);
    * coverage of every traffic group/band/shape id, car frame, cloud kind, roadside type x approach, each
      TOD/LEG set, each placement type x approach, all wheel positions and the collision latch bits.
  Exit 1 on stale tables or any mismatch.  Reports: build/gb_logic/sprites_vectors.bin,
  build/gb_logic/sprites_check.json, build/gb_logic/spr_gen_report.json.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_sprite_gen.py') --check
    if ($LASTEXITCODE -ne 0) { throw 'GB sprite tiles/data are stale' }
    & python -I (Join-Path $root 'tools\gb_host_sprites.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB sprite host check FAILED' }
} finally {
    Pop-Location
}
