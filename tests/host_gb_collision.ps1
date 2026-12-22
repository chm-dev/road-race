<#
.SYNOPSIS
  GB/GBC collision decision host check (no emulator): src/gb/game/collision.c against
  tools/atari_collision_model.py (decision fuzz + exhaustive skid tick).

.DESCRIPTION
  python -I tools/gb_tables_gen.py --check   tables_road.c/h are current
  python -I tools/gb_host_collision.py       compiles the C with zig cc and compares against the model.
  Exit 1 on stale tables or any mismatch.  Report: build/gb_logic/coll_vectors.bin.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_tables_gen.py') --check
    if ($LASTEXITCODE -ne 0) { throw 'gb tables are stale' }
    & python -I (Join-Path $root 'tools\gb_host_collision.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB collision host check FAILED' }
} finally {
    Pop-Location
}
