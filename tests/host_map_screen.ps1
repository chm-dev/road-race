# host_map_screen.ps1 - Stage 6 map 2 x 1 host checks (no emulator).
#   1. tools/nes_map_screen_2x1.py: the bank-6 map data (src/nes/gen/map_screen_data.s) is regenerated from the sources
#      and must match the written file byte for byte (gen + check; the generator fails on any budget or slot clash).
#   2. Mesen results, if present (written by node tools/nes_map_screen_trace.mjs [chr|marker|text|place|mph]; the
#      emulator runs themselves are not repeated here, so re-run them after a new build):
#        tools/nes_map_chr_check.py           all CHR slots after map visits against the boot dump
#        tools/nes_map_marker_2x1_check.py    arrow and ring against the Altirra screenshots and the city crosses
#        tools/nes_map_text_2x_check.py       text in VRAM
#   2026-12-11: the 2 x 1 picture check (nes_map_screen_2x1_check.py, fed by the default trace / mesen_map.json) was
#   removed at the user's request; the map generators (nes_map_screen_2x1.py gen above) stay.
# Usage: powershell -File tests/host_map_screen.ps1      (exit 0 = PASS)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

python -I -B tools/nes_map_screen_2x1.py gen
if ($LASTEXITCODE -ne 0) { Write-Host 'FAIL nes_map_screen_2x1 gen/check'; exit 1 }

$checks = @(
    @('mesen_chr.json',    'tools/nes_map_chr_check.py',         'chr'),
    @('mesen_marker.json', 'tools/nes_map_marker_2x1_check.py',  'marker'),
    @('mesen_text.json',   'tools/nes_map_text_2x_check.py',     'text')
)
foreach ($c in $checks) {
    if (Test-Path (Join-Path $root "build/map_scratch/$($c[0])")) {
        python -I -B $c[1]
        if ($LASTEXITCODE -ne 0) { Write-Host "FAIL $($c[1])"; exit 1 }
    } else {
        Write-Host "SKIP $($c[1]): no build/map_scratch/$($c[0]) (run node tools/nes_map_screen_trace.mjs $($c[2]))"
    }
}
Write-Host 'PASS host_map_screen'
exit 0
