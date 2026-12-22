<#
.SYNOPSIS
  GB/GBC traffic logic host check (no emulator): src/gb/game/traffic.c and the odd-frame geometry
  gb_road_geometry_odd (road.c) against tools/atari_traffic_model.py / tools/road_model.py.

.DESCRIPTION
  python -I tools/gb_tables_gen.py --check   tables_road.c/h are current
  python -I tools/gb_host_traffic.py         compiles the C with zig cc, runs the 7 road traces and
                                             seeded random states through the C and the validated Python
                                             models (object_step single + combined with curve_step, odd
                                             geometry with projection, roadside_step, hazard_attr, leg,
                                             RANDOM LFSR) and compares byte-exact.
  Exit 1 on stale tables or any mismatch.  Report: build/gb_logic/traffic_vectors.bin.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_tables_gen.py') --check
    if ($LASTEXITCODE -ne 0) { throw 'gb tables are stale' }
    & python -I (Join-Path $root 'tools\gb_host_traffic.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB traffic host check FAILED' }
} finally {
    Pop-Location
}
