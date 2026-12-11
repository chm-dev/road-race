<#
.SYNOPSIS
  Stage 7 host check (no emulator): the NES sound asm of the BUILT ROM (src/nes/snd.s, the engine stores of speed.s)
  against tools/nes_sound_render.py convert(), tools/atari_sound_model.py and the tests/data/re_snd_*.json captures.

.DESCRIPTION
  python -I tools/host_sound.py: converter + APU writes, engine (capture states and fuzz), frame dispatch, cycles.
  Build first (./build.ps1). Exit 1 on any mismatch. Needs numpy (the converter model). Mesen check: tests/nes_sound.mjs.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
& python -I (Join-Path $root 'tools\host_sound.py') @args
if ($LASTEXITCODE -ne 0) { throw 'sound host check FAILED' }
