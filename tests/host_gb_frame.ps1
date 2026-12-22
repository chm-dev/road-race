<#
.SYNOPSIS
  GB/GBC driving-frame composition host check (no emulator): the single composite
  gb_drive_frame_logic() against the NES _rd_frame drive routines in the host 6502.

.DESCRIPTION
  python -I tools/gb_host_frame.py   compiles src/gb/game/drive_frame.c with the driving modules
                                     (zig cc), builds the NES reference ROM into build/gb_logic/
                                     nes_ref.nes (never roms/) when stale, runs real Atari trace
                                     states, collision-display states, seeded random/crafted states
                                     and multi-frame chains through the composite, and compares
                                     byte-exact against the NES _rd_frame drive portion (speed,
                                     collision, city, steer, curve/objects, geometry/car_x,
                                     dashboard, pump, markings/roadside, wheels, dash tail).

  Exit 1 on any mismatch.  Report: build/gb_logic/frame_vectors.bin, build/gb_logic/frame_out.bin.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_host_frame.py') @args
    if ($LASTEXITCODE -ne 0) { throw 'GB frame host check FAILED' }
} finally {
    Pop-Location
}
