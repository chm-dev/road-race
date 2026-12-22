# host_gb_render_fast.ps1 - host differential check of the fast GB driving-screen builder
# (src/gb/render_fast.c) against the C reference (src/gb/render_build.c) and the Python reference
# vectors from tools/gb_host_render.py: 7,938 vectors (4,938 traced frames + 3,000 random states)
# x 2 machine modes x 2 render banks, sequential (exercises the fast builder's persistent
# per-bank event/dashboard state), plus a seeded 100,000-state fuzz (GB_FAST_FUZZ overrides).
#
#   .\tests\host_gb_render_fast.ps1
#
# Compiles with zig cc into build/gb_perf/ (vectors regenerated each run).  Exit 1 on mismatch.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
python -I -B tools/gb_host_render_fast.py
exit $LASTEXITCODE
