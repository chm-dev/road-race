<#
.SYNOPSIS
  GB/GBC sound converter host check (no emulator): src/gb/game/sound.c against
  tools/gb_sound_convert.py (which is itself checked against the NES converter's decisions).

.DESCRIPTION
  python -I tools/gb_host_sound.py   checks sound_tables.h is current, runs the Python reference
                                     selfcheck vs nes_sound_render.convert(), compiles the C with zig cc,
                                     compares the 20-byte channel state on every POKEY capture frame and
                                     30,000 seeded random states.  Exit 1 on mismatch.
  Regenerate the tables with: python -I tools/gb_sound_convert.py gen
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_host_sound.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB sound host check FAILED' }
} finally {
    Pop-Location
}
