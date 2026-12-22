# host_gb_screens.ps1 - host differential check of the GB/GBC non-gameplay screens
# (src/gb/screens.c): full screen composer (map, final standings, name entry, route view; GBC + DMG)
# against the independent Python reference tools/gb_host_screens.py, plus the pixel comparison of the
# reference renders with the design mockups in shots/gb_screens/.
#
#   .\tests\host_gb_screens.ps1
#
# Compiles tests/host_gb/host_screens.c + src/gb/screens.c + src/gb/gen/screen_data.c with zig cc
# into build/gb_screens_impl/ (vectors regenerated each run).  Exit 1 on mismatch.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
python -I -B tools/gb_host_screens.py
exit $LASTEXITCODE
