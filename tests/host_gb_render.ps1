# host_gb_render.ps1 - host differential check of the GB driving-screen renderer core
# (src/gb/render.c): 144-entry per-line table + colour schedule vs tools/gb_render_ref.py on all
# traced frames of the road model and seeded random states; also validates the reference rules
# against tools/road_model.py decode + the asset row allocation.
#
#   .\tests\host_gb_render.ps1
#
# Compiles with zig cc into build/gb_render/ (vectors regenerated each run).  Exit 1 on mismatch.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
python -I -B tools/gb_host_render.py
exit $LASTEXITCODE
