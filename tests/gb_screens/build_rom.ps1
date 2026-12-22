# build_rom.ps1 - build the standalone Gearboy test ROM for the non-gameplay screens.
#   .\tests\gb_screens\build_rom.ps1
# Sources (test-only, not the platform main): tests/gb_screens/test_main.c, test_stubs.c,
# src/gb/screens.c, src/gb/screen_plat.c, src/gb/gen/screen_data.c, src/gb/gen/screen_pat.c,
# src/gb/screen_dash.c, src/gb/gen/screen_dash_data.c.  Link: MBC5+RAM, 16 banks (256 KiB; the
# screen base data lives in bank 2, static patterns in bank 7, the live dashboard model + compose
# helper in bank 8), dual GBC/DMG header ($80).  Output:
# build/gb_screens_impl/screens_test.gb/.noi/.map.  Never touches roms/.
param(
    [string]$Name = 'screens_test',
    [int]$Banks = 16
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$lcc = Join-Path $root 'gbdk\bin\lcc.exe'
$out = Join-Path $root 'build\gb_screens_impl'
$obj = Join-Path $out 'obj'
New-Item -ItemType Directory -Force $obj | Out-Null
$srcs = @(
    'tests/gb_screens/test_main.c',
    'tests/gb_screens/test_stubs.c',
    'src/gb/screen_plat.c',
    'src/gb/screens.c',
    'src/gb/gen/screen_data.c',
    'src/gb/gen/screen_pat.c',
    'src/gb/screen_dash.c',
    'src/gb/gen/screen_dash_data.c'
)
$objs = @()
foreach ($s in $srcs) {
    $o = Join-Path $obj (($s -replace '[\\/]', '_') -replace '\.c$', '.o')
    & $lcc -msm83:gb -Isrc -Isrc/gb -Isrc/gb/game -c -o $o $s
    if ($LASTEXITCODE -ne 0) { Write-Host "compile failed: $s" -ForegroundColor Red; exit 1 }
    $objs += $o
}
$rom = Join-Path $out "$Name.gb"
& $lcc -msm83:gb -Wl-j -Wl-m -Wl-yt0x1B -Wl-ya1 "-Wl-yo$Banks" -Wm-yc -Wm-ynSCREENTEST -o $rom @objs
if ($LASTEXITCODE -ne 0) { Write-Host 'link failed' -ForegroundColor Red; exit 1 }
if (-not (Test-Path $rom)) { Write-Host 'link produced no ROM' -ForegroundColor Red; exit 1 }
$size = (Get-Item $rom).Length
if ($size -ne $Banks * 16384) { Write-Host "ROM size $size, expected $($Banks * 16384)" -ForegroundColor Red; exit 1 }
Write-Host "Built $rom ($size bytes; .noi/.map beside it)" -ForegroundColor Green
