<#
.SYNOPSIS
  GB/GBC road logic host check (no emulator): src/gb/game/road.c against tools/road_model.py.

.DESCRIPTION
  python -I tools/gb_tables_gen.py --check   tables_road.c/h are current
  python -I tools/gb_host_road.py            compiles the C with zig cc, runs the real road traces + seeded
                                             random states through the C and the validated Python model, and
                                             compares the whole Atari zero page + horizon LMS after each function.
  Exit 1 on any stale table or mismatch.  Report: build/gb_logic/road_vectors.bin.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_tables_gen.py') --check
    if ($LASTEXITCODE -ne 0) { throw 'gb tables are stale' }
    & python -I (Join-Path $root 'tools\gb_host_road.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB road host check FAILED' }
} finally {
    Pop-Location
}
