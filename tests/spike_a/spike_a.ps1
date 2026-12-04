<#
.SYNOPSIS
  Build Stage 3 prototype A (per-scanline X+Y kernel road) -> roms/spike_a.nes.  NOT the game ROM.

.DESCRIPTION
  1. python -I tools/spike_a_layout.py gen --traces day,night   (unless -NoGen): tests/spike_a/gen/*
  2. lcc -mmos6502:nes -no-crt: src/nes/crt0.s (first, unchanged), src/nes/nmi.s (unchanged),
     tests/spike_a/*.s, gen/*.s, main_a.c.  -Wl-j -Wl-m for the .noi/.map.
  3. Patches the iNES header to VERTICAL mirroring (two nametables side by side, 512 px: the road rows
     need 445 px).  The main ROM (build.ps1) is untouched and stays single-screen.
  4. Checks (the linker does not): ROM size / mapper, fixed bank below _SPKTAB, _SPKTAB page-aligned,
     _SPKSTREAM inside bank 0, zero page below $78 (the Atari work area $78-$E5 is used at its own
     addresses by atari_road.s), RAM, kernel hit-poll loops in one page.

.EXAMPLE
  ./tests/spike_a/spike_a.ps1
#>
[CmdletBinding()]
param(
    [switch]$NoGen,
    [string]$Traces = 'day,night'
)
$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$lcc     = Join-Path $repoRoot 'gbdk\bin\lcc.exe'
$spk     = $PSScriptRoot
$gen     = Join-Path $spk 'gen'
$objDir  = Join-Path $repoRoot 'build\spike_a\obj'
$romDir  = Join-Path $repoRoot 'roms'
$romPath = Join-Path $romDir 'spike_a.nes'
$noiPath = Join-Path $romDir 'spike_a.noi'
$mapPath = Join-Path $romDir 'spike_a.map'

$SpkTabBase    = 0xF400    # TX, TC, TN, VAR, T0800 (page-aligned) + Atari tables
$StreamBase    = 0x8000    # bank 0 (selected at reset, never switched here)
$SpkDataBase   = 0xE000    # CHR, nametables, colour LUT (init only)
$AtariZp       = 0x78      # first Atari work byte used at its own address

if (-not $NoGen) {
    Write-Host "GEN tools/spike_a_layout.py gen --traces $Traces"
    & python -I (Join-Path $repoRoot 'tools\spike_a_layout.py') gen --traces $Traces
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
$linkFlags = @(
    '-mmos6502:nes', '-no-crt', '-Wl-j', '-Wl-m'
    ('-Wl-b_SPKTAB=0x{0:X4}' -f $SpkTabBase)
    ('-Wl-b_SPKSTREAM=0x{0:X4}' -f $StreamBase)
    ('-Wl-b_SPKDATA=0x{0:X4}' -f $SpkDataBase)
)
Write-Host "LD  $romPath"
$linkOut = & $lcc @linkFlags '-o' $romPath @objects 2>&1
$linkOut = $linkOut | ForEach-Object { "$_" } | Where-Object { $_ -and $_ -notmatch 'RemoteException' }
$linkOut | ForEach-Object { Write-Host "    $_" }
if ($LASTEXITCODE -ne 0) { throw 'Link failed' }
$bad = $linkOut | Select-String -Pattern 'Undefined|ASlink-Warning|ASlink-Error|multiple definition'
if ($bad) { throw "Linker reported problems:`n$($bad -join "`n")" }
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $romDir 'spike_a.ihx'), (Join-Path $romDir 'spike_a.rom')
foreach ($f in $romPath, $noiPath, $mapPath) { if (-not (Test-Path $f)) { throw "Not produced: $f" } }

# ---------------------------------------------------------------- symbols / areas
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
function Area([string]$n) { $areas | Where-Object Name -eq $n | Select-Object -First 1 }

# ---------------------------------------------------------------- header: vertical mirroring
$rom = [IO.File]::ReadAllBytes($romPath)
if ($rom[0] -ne 0x4E -or $rom[1] -ne 0x45 -or $rom[2] -ne 0x53 -or $rom[3] -ne 0x1A) { throw 'Missing iNES magic' }
$mapper = (($rom[6] -shr 4) -band 0x0F) -bor ($rom[7] -band 0xF0)
if ($mapper -ne 30) { throw "Mapper $mapper, expected 30" }
if ($rom[5] -ne 0) { throw 'expected CHR-RAM' }
$rom[6] = [byte](($rom[6] -band 0xF0) -bor 0x01)          # mapper 30: bits 3,0 = %01 vertical
[IO.File]::WriteAllBytes($romPath, $rom)
$prg = [int]$rom[4]
if ($prg -ne 2) { throw "PRG banks $prg, expected 2 (32 KiB): something overflowed" }
if ($rom.Length -ne 16 + $prg * 16384) { throw "ROM size $($rom.Length)" }

# ---------------------------------------------------------------- layout checks
$tab = Area '_SPKTAB'; $str = Area '_SPKSTREAM'
if (-not $tab -or $tab.Addr -ne $SpkTabBase -or ($tab.Addr -band 0xFF)) { throw '_SPKTAB not at its page' }
if (($tab.Addr + $tab.Size) -gt 0xFFFA) { throw '_SPKTAB runs into the vectors' }
if (-not $str -or $str.Addr -ne $StreamBase -or ($str.Addr + $str.Size) -gt 0xC000) { throw ('_SPKSTREAM {0} bytes does not fit bank 0' -f $str.Size) }
$dat = Area '_SPKDATA'
if (-not $dat -or $dat.Addr -ne $SpkDataBase -or ($dat.Addr + $dat.Size) -gt $SpkTabBase) { throw '_SPKDATA misplaced or runs into _SPKTAB' }
$fixed = $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0xC000 -and $_.Name -notin '_SPKTAB', '_SPKDATA' -and $_.Name -notlike 'VECTORS*' }
$fixedEnd = [int]($fixed | ForEach-Object { $_.Addr + $_.Size } | Measure-Object -Maximum).Maximum
if ($fixedEnd -gt $SpkDataBase) { throw ('fixed-bank code end 0x{0:X4} runs into _SPKDATA 0x{1:X4}' -f $fixedEnd, $SpkDataBase) }
foreach ($t in '_spk_TX', '_spk_TC', '_spk_TN', '_spk_var', '_T0800') {
    if ((Sym $t) -band 0xFF) { throw "$t not page-aligned" }
}
$k0 = Sym '_spk_kernel'; $kh = Sym '_kxa_hit'
if ([math]::Floor($k0 / 256) -ne [math]::Floor($kh / 256)) { throw 'kernel hit-poll loops cross a page' }
$zpEnd = (Sym 's__ZP') + (Sym 'l__ZP')
if ($zpEnd -gt $AtariZp) { throw ('_ZP ends at 0x{0:X2}, inside the Atari work area $78-$E5' -f $zpEnd) }
$ramEnd = [math]::Max((Sym 's__HEAP'), (Sym 's__BSS') + (Sym 'l__BSS'))
if ($ramEnd -gt 0x0800) { throw 'RAM overflow' }

# ---------------------------------------------------------------- report
$kern = (Sym '_kxa_done') - $k0
Write-Host ('ROM  {0} bytes, mapper 30, PRG 2 x 16 KiB, CHR-RAM, VERTICAL mirroring (patched)' -f $rom.Length)
Write-Host ('FIX  code end 0x{0:X4} ({1} free below _SPKDATA); _SPKDATA {2} bytes ({3} free); _SPKTAB 0x{4:X4} {5} bytes ({6} free to $FFFA); kernel {7} bytes' -f $fixedEnd, ($SpkDataBase - $fixedEnd), $dat.Size, ($SpkTabBase - $SpkDataBase - $dat.Size), $tab.Addr, $tab.Size, (0xFFFA - $tab.Addr - $tab.Size), $kern)
Write-Host ('BANK0 _SPKSTREAM {0} bytes ({1} free)' -f $str.Size, (0x4000 - $str.Size))
foreach ($a in $areas | Where-Object { $_.Size -gt 0 } | Sort-Object Addr) { Write-Host ('       {0,-14} 0x{1:X4}  {2,5} bytes' -f $a.Name, $a.Addr, $a.Size) }
$zpFree = (0x78 - $zpEnd) + (0x100 - 0xE6)
Write-Host ('ZP   used to 0x{0:X2} ({1} bytes) + Atari work area $78-$E5 (110 bytes) at its own addresses; {2} ZP bytes free' -f ($zpEnd - 1), ($zpEnd - 0x20), $zpFree)
Write-Host ('RAM  BSS/DATA end 0x{0:X4}: {1} bytes free of $0300-$07FF' -f $ramEnd, (0x0800 - $ramEnd))
Write-Host "OK   $romPath"
