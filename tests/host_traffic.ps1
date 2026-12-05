<#
.SYNOPSIS
  Stage 5 step 2 host check (no emulator): the NES road-object asm of the BUILT ROM against the ORIGINAL Atari bytes.

.DESCRIPTION
  python -I tools/host_traffic.py: loads roms/road_race.nes (bank 0 at $8000, fixed bank at $C000) + .noi and the
  Atari load image into the host 6502 interpreter of tools/atari_traffic_model.py; same inputs, same injected RANDOM
  bytes, byte-exact on every output:
    1. police_hold $AC77; 2. object step $ACDD-$AEE0 (count, band shift, spawn, hazards, $76, radar_trigger, $09);
    3. road_geometry $AF85-$B177 both parities (odd: projection $B07F-$B170); 4. D33 even frame ($7D-$96, $7C) after
    the odd pass; 5. roadside $B280-$B30F; 6. frame order: _rd_road_step vs $ACDD-$B1DF (+ band ends from ($09));
    7. RANDOM routine + odds over the full LFSR period; 8. D20 $7C vs the live odd frames.
  Every frame of the 7 road traces + seeded fuzz over every path. Build first (./build.ps1). Exit 1 on any mismatch.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
& python -I (Join-Path $root 'tools\host_traffic.py') @args
if ($LASTEXITCODE -ne 0) { throw 'traffic host check FAILED' }
