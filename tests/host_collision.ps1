<#
.SYNOPSIS
  Stage 5 step 4 host check of the NES collisions (no emulator): the BUILT ROM's _coll (via _coll_call, bank 5) and the skid
  tick ($A5AD, speed.s L_A5AD) against tools/nes_coll_ref.py and tools/atari_collision_model.py.

.DESCRIPTION
  python -I tools/host_collision.py: table hash (src/nes/gen/coll_tab.s == tests/data/coll_tab.s), the Atari constants of the
  ROM (tab_1066 / tab_106B / tab_9320 / gear table), every display of tests/data/re_coll_*.json.gz and re_sprites_*.json.gz,
  200,000 seeded random states (edge-biased, in the game's domain), 20,000 grid cases, and the skid tick for all 65,536
  ($02, $69) pairs through _rd_speed.  Compared: $0F, $10, $5F, $1F, $69, $15, $11, $BDB6; every store is trapped.
  Build first (./build.ps1).  Report: build/host_collision.json.  Exit 1 on any mismatch.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
& python -I (Join-Path $root 'tools\host_collision.py') --random 200000 --grid 20000 --limit 0 --tick 65536 --max-cycles 100000 @args
if ($LASTEXITCODE -ne 0) { throw 'collision host check FAILED' }
& python -I (Join-Path $root 'tools\host_speed.py')
if ($LASTEXITCODE -ne 0) { throw 'speed host check FAILED (run tests/host_speed.ps1)' }
exit 0
