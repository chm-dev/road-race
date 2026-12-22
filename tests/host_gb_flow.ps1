<#
.SYNOPSIS
  GB/GBC flow / race / map / standings / input host check (no emulator): the modules
  flow.c, race.c, map.c, standings.c, input.c against tools/nes_flow_model.py, the NES port
  reference and the Atari live captures tests/data/atari_flow_s62b.json.

.DESCRIPTION
  python -I tools/gb_flow_tables_gen.py --check   tables_flow.c/h are current
  python -I tools/gb_host_flow.py                 compiles tests/host_gb/host_flow.c + the game
                                                  modules with zig cc, writes binary vectors
                                                  (model-exact states, field_place model, the NES
                                                  state-machine reference sequences and the live
                                                  Atari captures) and runs them through the C.
  Exit 1 on a stale table or any mismatch.  Report: build/gb_logic/flow_vectors.bin.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_flow_tables_gen.py') --check
    if ($LASTEXITCODE -ne 0) { throw 'gb flow tables are stale' }
    & python -I (Join-Path $root 'tools\gb_host_flow.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB flow host check FAILED' }
} finally {
    Pop-Location
}
