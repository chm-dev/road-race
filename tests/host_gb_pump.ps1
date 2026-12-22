<#
.SYNOPSIS
  GB/GBC pump host check (no emulator): src/gb/game/pump.c against tools/atari_pump_model.py.

.DESCRIPTION
  python -I tools/gb_host_pump.py   compiles the C with zig cc, runs pump_fill edge states, 30,000 random
                                    pump_entry states and all beep countdown values through C and the model.
  Exit 1 on any mismatch.  Report: build/gb_logic/pump_vectors.bin.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_host_pump.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB pump host check FAILED' }
} finally {
    Pop-Location
}
