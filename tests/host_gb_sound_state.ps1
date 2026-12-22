<#
.SYNOPSIS
  GB/GBC sound state + APU apply host checks (no emulator).

.DESCRIPTION
  1. python -I tools/gb_sound_state_gen.py --check   tune tables sound_tables_state.c/h current
  2. python -I tools/gb_host_sound_state.py          virtual POKEY state machine (sound_state.c +
                                                     the channel-1 writes of speed.c) against
                                                     tools/atari_sound_model.py on the re_snd_*
                                                     captures, the tune captures and seeded random
                                                     states (engine/skid/brake/off-road/push/police/
                                                     pump/dead/siren/beeps/blown/repair/tunes/maps).
  3. python -I tools/gb_host_sound_apply.py          pure APU register-write machine (sound.c) against
                                                     tools/gb_sound_apply.py (directed boot/off/on/
                                                     retrigger/duty/frequency/noise/wave/volume-0,
                                                     converter-driven capture sequences, random).
  The converter itself is checked by tests/host_gb_sound.ps1; both use zig cc.
  Exit 1 on stale tables or any mismatch.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -I (Join-Path $root 'tools\gb_sound_state_gen.py') --check
    if ($LASTEXITCODE -ne 0) { throw 'sound_tables_state is stale: run python -I tools/gb_sound_state_gen.py' }
    & python -I (Join-Path $root 'tools\gb_host_sound_state.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB sound state host check FAILED' }
    & python -I (Join-Path $root 'tools\gb_host_sound_apply.py')
    if ($LASTEXITCODE -ne 0) { throw 'GB sound apply host check FAILED' }
} finally {
    Pop-Location
}
