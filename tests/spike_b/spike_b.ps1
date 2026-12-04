<#
.SYNOPSIS
  Build Stage 3 prototype B (tile road) -> roms/spike_b.nes.  NOT the game.

.DESCRIPTION
  Own copies of the runtime (tests/spike_b/crt0.s, nmi.s) + split.s (two mid-frame scroll splits)
  + road.s (live path) + main.c + generated data tests/spike_b/gen/*.c (tools/spike_b_gen.py).
  Link: -no-crt -Wl-j -Wl-m, PRG 16 x 16 KiB (mapper 30 / UNROM-512, data in banks 1-8),
  _SPLIT page at $FF00.  The iNES header is patched to VERTICAL mirroring (two nametables side by
  side: the horizon strip is 512 px wide).  Checks: ROM size/header, fixed bank below $FF00,
  split code in one page, zero page, RAM, stripe buffer vs stack.

.EXAMPLE
  python -I tools/spike_b_gen.py ; ./tests/spike_b/spike_b.ps1
#>
[CmdletBinding()]
param([switch]$Clean)
$ErrorActionPreference = 'Stop'

$root    = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$lcc     = Join-Path $root 'gbdk\bin\lcc.exe'
$srcDir  = $PSScriptRoot
$genDir  = Join-Path $srcDir 'gen'
$objDir  = Join-Path $root 'build\scratch\spike_b\obj'
$romDir  = Join-Path $root 'roms'
$rom     = Join-Path $romDir 'spike_b.nes'
$noi     = Join-Path $romDir 'spike_b.noi'
$map     = Join-Path $romDir 'spike_b.map'
$Banks   = 16
$SplitBase = 0xFF00

if ($Clean) { Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $objDir }
New-Item -ItemType Directory -Force -Path $objDir, $romDir | Out-Null
Remove-Item -Force -ErrorAction SilentlyContinue $rom, $noi, $map

$sources = @(
    Get-Item (Join-Path $srcDir 'crt0.s')
    Get-Item (Join-Path $srcDir 'nmi.s')
    Get-Item (Join-Path $srcDir 'split.s')
    Get-Item (Join-Path $srcDir 'road.s')
    Get-Item (Join-Path $srcDir 'main.c')
    Get-ChildItem -Path $genDir -Filter '*.c' -File | Sort-Object Name
)
$cflags = @('-mmos6502:nes', "-I$srcDir", '-Wf--opt-code-size')
$objs = @()
foreach ($s in $sources) {
    $o = Join-Path $objDir ($s.Name -replace '\.[cs]$', '.o')
    if ($s.DirectoryName -eq $genDir) { $o = Join-Path $objDir ('gen_' + ($s.Name -replace '\.c$', '.o')) }
    Write-Host "CC  $($s.Name)"
    $out = & $lcc @cflags '-c' '-o' $o $s.FullName 2>&1
    $out | ForEach-Object { "$_" } | Where-Object { $_ -and $_ -notmatch 'RemoteException' } | ForEach-Object { Write-Host "    $_" }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $o)) { throw "compile failed: $($s.Name)" }
    $objs += $o
}
$lflags = @('-mmos6502:nes', '-no-crt', '-Wl-j', '-Wl-m', "-Wm-yo$Banks", ('-Wl-b_SPLIT=0x{0:X4}' -f $SplitBase))
Write-Host "LD  $rom"
$lo = & $lcc @lflags '-o' $rom @objs 2>&1
$lo = $lo | ForEach-Object { "$_" } | Where-Object { $_ -and $_ -notmatch 'RemoteException' }
$lo | ForEach-Object { Write-Host "    $_" }
if ($LASTEXITCODE -ne 0) { throw 'link failed' }
if ($lo | Select-String -Pattern 'Undefined|ASlink-Warning|ASlink-Error|multiple definition') { throw 'linker problems' }
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $romDir 'spike_b.ihx'), (Join-Path $romDir 'spike_b.rom')

# ---- symbols and areas
$sym = @{}
foreach ($l in Get-Content $noi) { if ($l -match '^DEF\s+(\S+)\s+0x([0-9A-Fa-f]+)\s*$') { $sym[$Matches[1]] = [Convert]::ToInt32($Matches[2], 16) } }
function S([string]$n) { if (-not $sym.ContainsKey($n)) { throw "symbol $n missing" }; $sym[$n] }
$areas = @()
foreach ($l in Get-Content $map) {
    if ($l -match '^(\S+)\s+([0-9A-F]{8})\s+([0-9A-F]{8})\s+=\s+\d+\.\s+bytes') {
        $areas += [pscustomobject]@{ Name = $Matches[1]; Addr = [Convert]::ToInt32($Matches[2], 16); Size = [Convert]::ToInt32($Matches[3], 16) }
    }
}

# ---- header: mapper 30, CHR-RAM, PRG banks, then patch mirroring to vertical
$b = [IO.File]::ReadAllBytes($rom)
if ($b[0] -ne 0x4E -or $b[3] -ne 0x1A) { throw 'no iNES header' }
$mapper = (($b[6] -shr 4) -band 0x0F) -bor ($b[7] -band 0xF0)
if ($mapper -ne 30) { throw "mapper $mapper" }
if ($b[4] -ne $Banks) { throw "PRG banks $($b[4]), expected $Banks" }
if ($b.Length -ne 16 + $Banks * 16384) { throw "ROM size $($b.Length)" }
$b[6] = ($b[6] -band 0xF0) -bor 0x01          # vertical mirroring (horizontal arrangement, 512 px wide)
[IO.File]::WriteAllBytes($rom, $b)

# ---- fixed bank, split page, data banks
$fixed = $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0xC000 -and $_.Addr -lt 0x10000 -and $_.Name -ne '_SPLIT' -and $_.Name -notlike 'VECTORS*' }
$fixedEnd = [int]($fixed | ForEach-Object { $_.Addr + $_.Size } | Measure-Object -Maximum).Maximum
if ($fixedEnd -gt $SplitBase) { throw ('fixed bank end 0x{0:X4} runs into the split page' -f $fixedEnd) }
$sp0 = S '_split_frame'; $sp1 = S '_sp_done'
if ([math]::Floor($sp0 / 256) -ne [math]::Floor(($sp1 + 1) / 256)) { throw 'split code crosses a page' }
if ((S '.identity') -ne 0xC000) { throw '.identity not at $C000' }
if ([math]::Floor((S '.nmi_draw_list') / 256) -ne 0xC1) { throw 'drain not in page $C100' }
$dataBanks = $areas | Where-Object { $_.Name -match '^_CODE_(\d+)$' -and $_.Size -gt 0 }
foreach ($a in $dataBanks) {
    if ($a.Size -gt 16384) { throw "$($a.Name) $($a.Size) bytes > 16 KiB" }
    Write-Host ('BANK {0,-8} {1,6} bytes' -f $a.Name, $a.Size)
}
$dataBytes = ($dataBanks | Measure-Object -Property Size -Sum).Sum

# ---- RAM
$zpEnd = (S 's__ZP') + (S 'l__ZP')
if ($zpEnd -gt 0x100) { throw 'zero page overflow' }
$bssEnd = (S 's__BSS') + (S 'l__BSS')
$heap = S 's__HEAP'
$ramEnd = [math]::Max($bssEnd, $heap)
if ($ramEnd -gt 0x0800) { throw ('RAM overflow: 0x{0:X4}' -f $ramEnd) }
$fixedUsed = [int]($areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0xC000 -and $_.Addr -lt 0x10000 } | Measure-Object -Property Size -Sum).Sum
Write-Host ('ROM  {0} bytes, mapper 30, PRG {1} x 16 KiB, CHR-RAM, header patched: VERTICAL mirroring' -f $b.Length, $Banks)
Write-Host ('DATA banks 1-{0}: {1} bytes' -f $dataBanks.Count, $dataBytes)
Write-Host ('FIX  fixed bank: {0} bytes used, end 0x{1:X4}; split 0x{2:X4}-0x{3:X4}' -f $fixedUsed, $fixedEnd, $sp0, $sp1)
Write-Host ('ZP   0x0000-0x{0:X4} used, {1} free' -f ($zpEnd - 1), (0x100 - $zpEnd))
Write-Host ('RAM  DATA/BSS 0x{0:X4}-0x{1:X4}, {2} bytes free below $0800 (stripe buffer: stack page $0100-$01A7)' -f (S 's__DATA'), $ramEnd, (0x800 - $ramEnd))
Write-Host "OK   $rom"
