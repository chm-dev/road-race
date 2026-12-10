<#
.SYNOPSIS
  Stage 6 map 2 x 1 host check (no emulator): map picture -> NES tiles at 2 x 1 (256 x 89, Y0 82, split line 136).

.DESCRIPTION
  1. python -I -B tools/nes_map_tiles_2x1.py gen     writes assets/nes/map2x1/ from the first-map picture bytes of
     build/state_trace_scratch/cond_snow_map_ram.bin (checked against shots/map_flash/pic_first_map.bin when present);
     fails on a table over budget.
  2. python -I -B tools/nes_map_tiles_2x1.py check   the picture rebuilt from the WRITTEN files, 0 pixels differ.
  The O7 (tools/nes_map_tiles_2x.py) and 1.5x generators are kept for the record and are not run here.
  Needs the dumps (build/ is local and git-ignored). Exit 1 on any failure.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$tool = Join-Path $root 'tools\nes_map_tiles_2x1.py'

& python -I -B $tool gen
if ($LASTEXITCODE -ne 0) { throw 'map tiles 2x1: generator FAILED (source or budget)' }
& python -I -B $tool check
if ($LASTEXITCODE -ne 0) { throw 'map tiles 2x1: reconstruction FAILED' }
Write-Output 'map tiles 2x1 host check PASS'
