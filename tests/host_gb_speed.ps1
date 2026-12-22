<#
.SYNOPSIS
  GB/GBC speed / steering / car-x host check (no emulator): src/gb/game/speed.c against the validated
  Atari models (tools/atari_speed_model.py, atari_steer_model.py, atari_traffic_model._car_x).

.DESCRIPTION
  python -I tools/gb_tables_gen.py --check   tables_road.c/h are current
  python -I tools/gb_host_speed.py           compiles the C with zig cc, runs re_speed_* trace frames and
                                             seeded random states through C and the Python models, compares.
  Exit 1 on stale tables or any mismatch.  Report: build/gb_logic/speed_vectors.bin.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_tables_gen.py') --check
    if ($LASTEXITCODE -ne 0) { throw 'gb tables are stale' }
    & python -I (Join-Path $root 'tools\gb_host_speed.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB speed host check FAILED' }
} finally {
    Pop-Location
}
