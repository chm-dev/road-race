<#
.SYNOPSIS
  Stage 6 flow host check (no emulator): the NES flow code (src/nes/flow.s, bank 5 of the BUILT ROM) against the
  Python model tools/nes_flow_model.py, routine by routine. Step 1: the model, the vector harness and this wrapper only.

.DESCRIPTION
  Order: the model self-test and the seeded model vectors (tools/nes_flow_host.py) need no data. If src/nes/flow.s is
  absent the wrapper prints NO NES FLOW CODE YET and exits 0 (no dump or trace is read). When flow.s exists it runs the
  model validation (`python -I tools/nes_flow_model.py check`, documented command; needs build/state_trace_scratch) and
  then the port check (tools/nes_flow_host.py, step 2; exits 2 until its executor exists). Exit 1 on failure.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\nes_flow_host.py')
    if ($LASTEXITCODE -eq 0 -and -not (Test-Path (Join-Path $root 'src\nes\flow.s'))) { exit 0 }
    if ($LASTEXITCODE -ne 0) { throw 'flow host harness FAILED' }
    & python -I (Join-Path $root 'tools\nes_flow_model.py') check
    if ($LASTEXITCODE -ne 0) { throw 'flow model validation FAILED' }
    # S6-2b: the built ROM's tune / new game / race end / rank code in the host 6502, and the live captures
    & python -I (Join-Path $root 'tools\host_race.py')
    if ($LASTEXITCODE -ne 0) { throw 'race host check FAILED' }
} finally {
    Pop-Location
}
