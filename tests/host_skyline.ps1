<#
.SYNOPSIS
  D20 skyline host check (no emulator): the generated skyline / mesa sets against the live Altirra bitmaps.

.DESCRIPTION
  python -I tools/nes_skyline_gen.py check:
    1. every live trace bitmap (tests/data/road_trace_*.json.gz: Albuquerque, Denver, Nashville, Houston skylines;
       mesa terrains $0A $0B $0D $0E): the NES rows decoded from src/nes/gen/sky_data.s (tiles + nametable rows, as
       the NMI uploads them) = the circle rows of the live bitmap on all 512 px, and every Atari pixel of rows 41-58
       (px 8-119) appears at its D15 position in its circle row;
    2. all 31 sets = the static rebuild (horizon_blit $80FC via tools/atari_skyline.py);
    3. mesa $0A circles 0-12 = prototype A's horizon rows (normal play unchanged);
    4. the runtime model of city.s (q div 3 table, YTAB, clamps) = the circle model on every reachable LMS / fine;
    5. colour tables = entry image (or tests/data/re_skyline_colours.json when a live capture exists).
  Exit 1 on any failure.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
& python -I (Join-Path $root 'tools\nes_skyline_gen.py') check
if ($LASTEXITCODE -ne 0) { throw 'skyline host check FAILED' }
