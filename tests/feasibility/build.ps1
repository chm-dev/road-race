<#
.SYNOPSIS
  Build the Stage 0 feasibility test ROM: build/feasibility/kernel_test.nes (+ .noi, .map).
.PARAMETER Mode
  Default k_mode baked into the ROM (bit0: 1 = X+Y kernel, bit1: VRAM load). The
  measure script can also change it at run time.
#>
param([int]$Mode = 1)
$ErrorActionPreference = 'Stop'
$root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$lcc = Join-Path $root 'gbdk\bin\lcc.exe'
$src = $PSScriptRoot
$out = Join-Path $root 'build\feasibility'
New-Item -ItemType Directory -Force $out | Out-Null
$rom = Join-Path $out 'kernel_test.nes'

python -I (Join-Path $src 'gen_tables.py')
if ($LASTEXITCODE) { throw 'gen_tables.py failed' }

Remove-Item (Join-Path $out 'kernel_test.*') -ErrorAction SilentlyContinue
& $lcc -mmos6502:nes "-DK_MODE_DEFAULT=$Mode" -Wl-j -Wl-m -o $rom `
    (Join-Path $src 'kernel_test.c') (Join-Path $src 'kernel.s') (Join-Path $src 'ktables.s')
if ($LASTEXITCODE -or -not (Test-Path $rom)) { throw "lcc failed ($LASTEXITCODE)" }

# --- checks (the linker does not fail on overlap/overflow) ---
$size = (Get-Item $rom).Length
$map = Get-Content (Join-Path $out 'kernel_test.map')
$codeLine = $map | Select-String -Pattern '^_CODE\s+([0-9A-F]{8})\s+([0-9A-F]{8})' | Select-Object -First 1
if (-not $codeLine) { throw '_CODE area not found in the .map' }
$codeStart = [Convert]::ToInt32($codeLine.Matches[0].Groups[1].Value, 16)
$codeSize = [Convert]::ToInt32($codeLine.Matches[0].Groups[2].Value, 16)
$codeEnd = $codeStart + $codeSize
$noi = Get-Content (Join-Path $out 'kernel_test.noi')
function Get-Sym($n) {
    $l = $noi | Select-String -Pattern "DEF\s+$n\s+0x([0-9A-Fa-f]+)" | Select-Object -First 1
    if (-not $l) { throw "symbol $n missing from .noi" }
    [Convert]::ToInt32($l.Matches[0].Groups[1].Value, 16)
}
$kx = Get-Sym '_kernel_x'; $kxyDone = Get-Sym '_kxy_done'
foreach ($t in '_kt_x', '_kt_y', '_kt_lo') { if ((Get-Sym $t) % 256) { throw "$t not page aligned" } }
if ([math]::Floor($kx / 256) -ne [math]::Floor(($kxyDone + 8) / 256)) { throw 'kernel code crosses a page' }
if ($codeStart -lt 0xF500 -and $codeEnd -gt 0xF000) {
    throw ('_CODE {0:X4}-{1:X4} overlaps the absolute kernel area F000-F4FF' -f $codeStart, $codeEnd)
}
"ROM $rom  $size bytes; _CODE {0:X4}-{1:X4}; kernel_x {2:X4}, kxy_done {3:X4}" -f $codeStart, $codeEnd, $kx, $kxyDone
