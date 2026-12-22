<#
.SYNOPSIS
  GB/GBC driving HUD / horizon host check (no emulator): steer_input + view/horizon scroll,
  city approach / distance / gas-due / skyline rise + city colours, dashboard values, message
  selection against the NES asm (host 6502 interpreter, built reference ROM) and the validated
  message model.

.DESCRIPTION
  python -I tools/gb_drive_tables_gen.py --check   tables_drive.c/h are current
  python -I tools/gb_host_drive.py                 compiles the C with zig cc, builds the NES
                                                   reference ROM into build/gb_logic/nes_ref.nes when
                                                   stale (never roms/), runs real trace states,
                                                   sound capture VBI states and seeded random states
                                                   through C and the NES asm / atari_sound_model
                                                   msg_index, compares byte-exact.
  Exit 1 on stale tables or any mismatch.  Report: build/gb_logic/drive_vectors.bin.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_drive_tables_gen.py') --check
    if ($LASTEXITCODE -ne 0) { throw 'gb drive tables are stale' }
    & python -I (Join-Path $root 'tools\gb_host_drive.py') @args
    if ($LASTEXITCODE -ne 0) { throw 'GB drive host check FAILED' }
} finally {
    Pop-Location
}
