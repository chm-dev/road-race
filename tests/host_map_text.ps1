# host_map_text.ps1 - Stage 6 map text host checks (no emulator).
#   1. tools/nes_map_text_1x.py: the Atari text model (OS font, mode-6 rows) against the 9 map dumps and 8 screenshots,
#      and the generated map_text_tab.s (still in the build).  gen, check, shot, neg.
#   2. tools/nes_map_text_2x_check.py host: the built layout (1:1, centred; docs/STAGE6_MAP_TEXT_CENTRED.md): the ET /
#      FROM / TO rows against the Atari RAM, the generator's tiles for all 27 cities, and the rows against the mockup
#      image shots/map_scale2/C_2x2_smalltext_legend.png.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

python -I -B tools/nes_map_text_1x.py
if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: gen/check/shot (exit $LASTEXITCODE)"; exit 1 }

python -I -B tools/nes_map_text_1x.py neg
if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: negative budget test (exit $LASTEXITCODE)"; exit 1 }

python -I -B tools/nes_map_text_2x_check.py host
if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: centred text layout (exit $LASTEXITCODE)"; exit 1 }

Write-Host "PASS: host_map_text (1.0x model gen, check, shot, neg; centred layout)"
exit 0
