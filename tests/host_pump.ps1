<#
.SYNOPSIS
  Stage 5 step 5 part 2 host check (no emulator): the NES pump asm (src/nes/pump.s, bank 5 of the BUILT ROM) against the
  Python model tools/atari_pump_model.py, byte for byte, plus the cycle worst case of the trampoline call.

.DESCRIPTION
  python -I tools/host_pump.py: runs _pump_call (the _FIXHI trampoline, A = mode) in the host 6502 interpreter of
  tools/atari_traffic_model.py, mode 0 (beep count + fill) and mode 1 (pump entry), against the model, 20,000 seeded
  random calls, every branch covered. Build first (./build.ps1). Exit 1 on any mismatch or uncovered branch.
  The Atari-trace check is tools/atari_pump_model.py check <traces>; the Mesen check is tools/nes_pump_trace.mjs.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
& python -I (Join-Path $root 'tools\host_pump.py') --fuzz 20000 --seed 5 @args
if ($LASTEXITCODE -ne 0) { throw 'pump host check FAILED' }
