<#
.SYNOPSIS
  Stage 5 step 3 M1 host check: player car wheels ($B508) + car OAM entries of the built -ChrBank 1 ROM vs the live
  Atari captures of the sprite model (tests/data/re_sprites_*.json.gz) and a fuzz of x / wheel / day-night.
  python -I tools/host_oam_car.py [--fuzz N] [--rom roms/road_race.nes]
#>
$root = Split-Path -Parent $PSScriptRoot
& python -I (Join-Path $root 'tools\host_oam_car.py') @args
exit $LASTEXITCODE
