<#
.SYNOPSIS
  Build the Stage 4 extras micro-benchmark ROM -> roms/spike_extras.nes.  NOT the game ROM.

.DESCRIPTION
  1. python -I tools/spike_extras_gen.py (unless -NoGen): tests/spike_extras/gen/xdata.s, xgen.h
  2. lcc -mmos6502:nes -no-crt: src/nes/crt0.s and src/nes/nmi.s (unchanged), tests/spike_extras/*.s,
     gen/*.s, *.c.  -Wl-j -Wl-m for the .noi/.map.  Tables (_XTAB) at $8000 (bank 0, never switched).
  3. Checks (the linker does not): mapper 30, 32 KiB, _XTAB at $8000 and inside bank 0, the PM1 window
     tables page-aligned and 512 bytes apart (xa.s relies on it), fixed-bank code below $FFFA, RAM.

.EXAMPLE
  ./tests/spike_extras/spike_extras.ps1
  node tests/spike_extras/measure_x.mjs 0 600     # Mesen on :9101, mode 0 (split dashboard), 600 frames
#>
[CmdletBinding()]
param([switch]$NoGen)
$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$lcc     = Join-Path $repoRoot 'gbdk\bin\lcc.exe'
$spk     = $PSScriptRoot
$gen     = Join-Path $spk 'gen'
$objDir  = Join-Path $repoRoot 'build\spike_extras\obj'
$romDir  = Join-Path $repoRoot 'roms'
$romPath = Join-Path $romDir 'spike_extras.nes'
$noiPath = Join-Path $romDir 'spike_extras.noi'
$mapPath = Join-Path $romDir 'spike_extras.map'
$XtabBase = 0x8000

if (-not $NoGen) {
    Write-Host 'GEN tools/spike_extras_gen.py'
    & python -I (Join-Path $repoRoot 'tools\spike_extras_gen.py')
    if ($LASTEXITCODE -ne 0) { throw 'generator failed' }
}
New-Item -ItemType Directory -Force -Path $objDir, $romDir | Out-Null
Remove-Item -Force -ErrorAction SilentlyContinue $romPath, $noiPath, $mapPath

$compileFlags = @('-mmos6502:nes', "-I$spk", '-Wf--opt-code-size')
$sources = @(
    Get-Item (Join-Path $repoRoot 'src\nes\crt0.s')
    Get-Item (Join-Path $repoRoot 'src\nes\nmi.s')
    Get-ChildItem -Path $spk -Filter '*.s' -File | Sort-Object Name
    Get-ChildItem -Path $gen -Filter '*.s' -File | Sort-Object Name
    Get-ChildItem -Path $spk -Filter '*.c' -File | Sort-Object Name
)
$objects = @()
foreach ($src in $sources) {
    $obj = Join-Path $objDir ($src.BaseName + '.o')
    Write-Host "CC  $($src.FullName.Substring($repoRoot.Length + 1))"
    $out = & $lcc @compileFlags '-c' '-o' $obj $src.FullName 2>&1
    $out | ForEach-Object { "$_" } | Where-Object { $_ -and $_ -notmatch 'RemoteException' } | ForEach-Object { Write-Host "    $_" }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $obj)) { throw "Compilation failed: $($src.Name)" }
    $objects += $obj
}
$linkFlags = @('-mmos6502:nes', '-no-crt', '-Wl-j', '-Wl-m', ('-Wl-b_XTAB=0x{0:X4}' -f $XtabBase))
Write-Host "LD  $romPath"
$linkOut = & $lcc @linkFlags '-o' $romPath @objects 2>&1
$linkOut = $linkOut | ForEach-Object { "$_" } | Where-Object { $_ -and $_ -notmatch 'RemoteException' }
$linkOut | ForEach-Object { Write-Host "    $_" }
if ($LASTEXITCODE -ne 0) { throw 'Link failed' }
$bad = $linkOut | Select-String -Pattern 'Undefined|ASlink-Warning|ASlink-Error|multiple definition'
if ($bad) { throw "Linker reported problems:`n$($bad -join "`n")" }
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $romDir 'spike_extras.ihx'), (Join-Path $romDir 'spike_extras.rom')
foreach ($f in $romPath, $noiPath, $mapPath) { if (-not (Test-Path $f)) { throw "Not produced: $f" } }

$noi = @{}
foreach ($line in Get-Content $noiPath) {
    if ($line -match '^DEF\s+(\S+)\s+0x([0-9A-Fa-f]+)\s*$') { $noi[$Matches[1]] = [Convert]::ToInt32($Matches[2], 16) }
}
function Sym([string]$n) { if (-not $noi.ContainsKey($n)) { throw "Symbol $n missing" }; $noi[$n] }
$areas = @()
foreach ($line in Get-Content $mapPath) {
    if ($line -match '^(\S+)\s+([0-9A-F]{8})\s+([0-9A-F]{8})\s+=\s+\d+\.\s+bytes\s+\(([^)]*)\)') {
        $areas += [pscustomobject]@{ Name = $Matches[1]; Addr = [Convert]::ToInt32($Matches[2], 16); Size = [Convert]::ToInt32($Matches[3], 16) }
    }
}

$rom = [IO.File]::ReadAllBytes($romPath)
if ($rom[0] -ne 0x4E -or $rom[1] -ne 0x45 -or $rom[2] -ne 0x53 -or $rom[3] -ne 0x1A) { throw 'Missing iNES magic' }
$mapper = (($rom[6] -shr 4) -band 0x0F) -bor ($rom[7] -band 0xF0)
if ($mapper -ne 30) { throw "Mapper $mapper, expected 30" }
if ([int]$rom[4] -ne 2 -or $rom.Length -ne 16 + 2 * 16384) { throw "PRG $($rom[4]) x 16 KiB / $($rom.Length) bytes: something overflowed" }

$xt = $areas | Where-Object Name -eq '_XTAB' | Select-Object -First 1
if (-not $xt -or $xt.Addr -ne $XtabBase -or ($xt.Addr + $xt.Size) -gt 0xC000) { throw '_XTAB misplaced or outside bank 0' }
$hi = Sym '_xd_pm1_hi'; $lo = Sym '_xd_pm1_lo'
if (($hi -band 0xFF) -or ($lo - $hi) -ne 512) { throw 'PM1 tables not page-aligned / 512 apart' }
$fixed = $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0xC000 -and $_.Name -notlike 'VECTORS*' }
$fixedEnd = [int]($fixed | ForEach-Object { $_.Addr + $_.Size } | Measure-Object -Maximum).Maximum
if ($fixedEnd -gt 0xFFFA) { throw ('fixed bank ends at 0x{0:X4}' -f $fixedEnd) }
$ramEnd = [math]::Max((Sym 's__HEAP'), (Sym 's__BSS') + (Sym 'l__BSS'))
if ($ramEnd -gt 0x0800) { throw 'RAM overflow' }
$zpEnd = (Sym 's__ZP') + (Sym 'l__ZP')
if ($zpEnd -gt 0x100) { throw 'ZP overflow' }

Write-Host ('ROM  {0} bytes, mapper 30; fixed bank code end 0x{1:X4}; _XTAB {2} bytes at 0x8000' -f $rom.Length, $fixedEnd, $xt.Size)
Write-Host ('RAM  BSS end 0x{0:X4}; ZP end 0x{1:X2}' -f $ramEnd, $zpEnd)
foreach ($n in '_oam_c', '_oam_a', '_coll_c', '_coll_a', '_dash_c', '_dash_a', '_zone_c', '_zone_a') { Write-Host ('     {0,-8} 0x{1:X4}' -f $n, (Sym $n)) }
Write-Host "OK   $romPath"
