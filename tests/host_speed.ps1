<#
.SYNOPSIS
  Stage 5 step 1 host check (no emulator): the NES speed asm of the BUILT ROM against the validated Atari model.

.DESCRIPTION
  python -I tools/host_speed.py: loads roms/road_race.nes (bank 0 at $8000, fixed bank at $C000) + .noi into the host
  6502 interpreter of tools/atari_traffic_model.py and runs src/nes/speed.s _rd_speed + dash.s _ds_every per frame,
  comparing 13 bytes ($5F $1E $1F $12 $19 $25 $2A $AC $1B $1C $CA $BB22 $8F10) with tools/atari_speed_model.py frame():
    1. one-step over tests/data/re_speed_*.json.gz (model vs live re-checked too);
    2. free run over the same traces (asm and model each carry their own state);
    3. 50,000 seeded random frames biased to the rule edges (static-only branches: police, pump, attract, ...);
    4. every model rule tag covered at least once.
  Then python -I tools/host_car_x.py: speed.s _rd_car_x ($B177-$B1D8, car x $3F + steering mask $27) vs the live road
  traces (frame k inputs -> frame k+1 zero page) and vs the original Atari bytes run from the load image (exhaustive).
  Build first (./build.ps1). Exit 1 on any mismatch or uncovered rule. Report: build/speed_scratch/host_speed.json.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
& python -I (Join-Path $root 'tools\host_speed.py') @args
if ($LASTEXITCODE -ne 0) { throw 'speed host check FAILED' }
& python -I (Join-Path $root 'tools\host_car_x.py')
if ($LASTEXITCODE -ne 0) { throw 'car x host check FAILED' }
