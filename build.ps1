<#
.SYNOPSIS
  Build the Road Race NES ROM with GBDK-2020 4.5.0 and our own crt0/NMI.

.DESCRIPTION
  Compiles src/*.c, src/nes/*.c and src/nes/*.s into build/obj, links
  roms/road_race.nes with -no-crt (src/nes/crt0.s linked FIRST: it fixes the
  area order), keeps the .noi/.map, and checks what the linker does not:
  unresolved symbols, ROM size/header, fixed-bank overflow past the kernel page
  and $FFFA, zero-page/RAM overflow, the kernel tables and kernel page.
  The .map is the source of truth; every number printed comes from it or the .noi.

  GBDK 4.5.0's NES target needs the -mmos6502:nes spelling (-mnes is rejected).
  -Wl-j writes the .noi read by tests/nes_*.mjs; -Wl-m writes the .map.

.PARAMETER Clean
  Delete build/obj and the ROM outputs first.

.EXAMPLE
  ./build.ps1
  ./build.ps1 -Clean
#>
[CmdletBinding()]
param(
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'

$repoRoot = $PSScriptRoot
$lcc      = Join-Path $repoRoot 'gbdk\bin\lcc.exe'
$srcRoot  = Join-Path $repoRoot 'src'
$nesSrc   = Join-Path $srcRoot 'nes'
$objDir   = Join-Path $repoRoot 'build\obj'
$romDir   = Join-Path $repoRoot 'roms'
$romPath  = Join-Path $romDir 'road_race.nes'
$noiPath  = Join-Path $romDir 'road_race.noi'
$mapPath  = Join-Path $romDir 'road_race.map'

# ---- fixed layout (docs/NES_RAM_MAP.md); build checks below enforce it ----
$KtramBase      = 0x069A   # kt_x $069A, kt_y $0700, kt_lo $0766 (3 x 102 bytes)
$KernelBase     = 0xFF00   # X+Y kernel page in the fixed bank
$ExpectPrgBanks = 2        # 32 KiB PRG: bank 0 (switchable, empty) + fixed bank
$RamEnd         = 0x0800

if (-not (Test-Path $lcc)) { throw "GBDK lcc not found at $lcc" }

if ($Clean) {
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $objDir
    Remove-Item -Force -ErrorAction SilentlyContinue $romPath, $noiPath, $mapPath
}
New-Item -ItemType Directory -Force -Path $objDir, $romDir | Out-Null
Remove-Item -Force -ErrorAction SilentlyContinue $romPath, $noiPath, $mapPath

$compileFlags = @('-mmos6502:nes', "-I$srcRoot", '-Wf--opt-code-size')

# crt0 first (area order), then the rest of the runtime, then C.
$sources = @(
    Get-Item (Join-Path $nesSrc 'crt0.s')
    Get-ChildItem -Path $nesSrc -Filter '*.s' -File | Where-Object Name -ne 'crt0.s' | Sort-Object Name
    Get-ChildItem -Path $srcRoot -Filter '*.c' -File | Sort-Object Name
    Get-ChildItem -Path $nesSrc -Filter '*.c' -File | Sort-Object Name
)

$objects = @()
foreach ($src in $sources) {
    $rel = $src.FullName.Substring($srcRoot.Length + 1)
    $obj = Join-Path $objDir (($rel -replace '[\\/]', '_') -replace '\.[cs]$', '.o')
    Write-Host "CC  $rel"
    $out = & $lcc @compileFlags '-c' '-o' $obj $src.FullName 2>&1
    $out | ForEach-Object { "$_" } | Where-Object { $_ -and $_ -notmatch 'RemoteException' } | ForEach-Object { Write-Host "    $_" }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $obj)) { throw "Compilation failed: $rel" }
    $objects += $obj
}

$linkFlags = @(
    '-mmos6502:nes'
    '-no-crt'                       # own runtime: src/nes/crt0.s
    '-Wl-j'                         # .noi symbols for the Mesen tests
    '-Wl-m'                         # .map
    ('-Wl-b_KTRAM=0x{0:X4}' -f $KtramBase)
    ('-Wl-b_KERNEL=0x{0:X4}' -f $KernelBase)
)
Write-Host "LD  $romPath"
$linkOut = & $lcc @linkFlags '-o' $romPath @objects 2>&1
$linkOut = $linkOut | ForEach-Object { "$_" } | Where-Object { $_ -and $_ -notmatch 'RemoteException' }
$linkOut | ForEach-Object { Write-Host "    $_" }
if ($LASTEXITCODE -ne 0) { throw 'Link failed' }
# sdld still writes a ROM with unresolved references set to 0: fail on any warning.
$bad = $linkOut | Select-String -Pattern 'Undefined|ASlink-Warning|ASlink-Error|multiple definition' -SimpleMatch:$false
if ($bad) { throw "Linker reported problems:`n$($bad -join "`n")" }

Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $romDir 'road_race.ihx'), (Join-Path $romDir 'road_race.rom')
foreach ($f in $romPath, $noiPath, $mapPath) { if (-not (Test-Path $f)) { throw "Not produced: $f" } }

# ---------------------------------------------------------------- symbols
$noi = @{}
foreach ($line in Get-Content $noiPath) {
    if ($line -match '^DEF\s+(\S+)\s+0x([0-9A-Fa-f]+)\s*$') { $noi[$Matches[1]] = [Convert]::ToInt32($Matches[2], 16) }
}
function Sym([string]$n) {
    if (-not $noi.ContainsKey($n)) { throw "Symbol $n missing from $noiPath" }
    $noi[$n]
}

# ---------------------------------------------------------------- areas from the .map
$areas = @()
foreach ($line in Get-Content $mapPath) {
    if ($line -match '^(\S+)\s+([0-9A-F]{8})\s+([0-9A-F]{8})\s+=\s+\d+\.\s+bytes\s+\(([^)]*)\)') {
        $areas += [pscustomobject]@{
            Name = $Matches[1]; Addr = [Convert]::ToInt32($Matches[2], 16)
            Size = [Convert]::ToInt32($Matches[3], 16); Flags = $Matches[4]
        }
    }
}
if (-not $areas) { throw "No areas parsed from $mapPath" }
function Area([string]$n) { $areas | Where-Object Name -eq $n | Select-Object -First 1 }

# GBDK's fake-LCD / deferred-ISR / TIM modules need the tables crt0.s aliases to 0.
foreach ($s in '.deferred_isr_run', '.deferred_isr_reset', '_add_LCD', '_add_VBL', '.tim_emulation') {
    if ($noi.ContainsKey($s) -or (Select-String -Path $mapPath -SimpleMatch " $s" -Quiet)) {
        throw "$s is linked: GBDK's deferred ISR / LCD / TIM code does not work with src/nes/crt0.s"
    }
}

# ---------------------------------------------------------------- ROM header / size
$rom = [IO.File]::ReadAllBytes($romPath)
if ($rom[0] -ne 0x4E -or $rom[1] -ne 0x45 -or $rom[2] -ne 0x53 -or $rom[3] -ne 0x1A) { throw 'Missing iNES magic' }
$prgBanks = [int]$rom[4]; $chrBanks = [int]$rom[5]
$mapper = (($rom[6] -shr 4) -band 0x0F) -bor ($rom[7] -band 0xF0)
if ($mapper -ne 30) { throw "Mapper $mapper, expected 30 (GBDK UNROM-512)" }
if ($chrBanks -ne 0) { throw "CHR-ROM banks $chrBanks, expected 0 (CHR-RAM)" }
if (($rom[6] -band 0x0F) -ne 0x08) {
    throw ("Header byte 6 low nibble 0x{0:X}, expected 0x8 (makenes -a 1 = single-screen, as the kernel assumes)" -f ($rom[6] -band 0x0F))
}
if ($prgBanks -ne $ExpectPrgBanks) { throw "PRG banks $prgBanks, expected $ExpectPrgBanks (fixed bank overflow grows the ROM silently)" }
$expectSize = 16 + $prgBanks * 16384
if ($rom.Length -ne $expectSize) { throw "ROM size $($rom.Length), header says $expectSize" }

# ---------------------------------------------------------------- fixed bank
$kern = Area '_KERNEL'
if (-not $kern -or $kern.Addr -ne $KernelBase) { throw '_KERNEL area missing or not at the kernel page' }
$fixed = $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0xC000 -and $_.Name -notin '_KERNEL' -and $_.Name -notlike 'VECTORS*' }
$fixedEnd = [int]($fixed | ForEach-Object { $_.Addr + $_.Size } | Measure-Object -Maximum).Maximum
if ($fixedEnd -gt $KernelBase) {
    throw ('Fixed-bank code/data end 0x{0:X4} runs into the kernel page 0x{1:X4}' -f $fixedEnd, $KernelBase)
}
$kernEnd = $kern.Addr + $kern.Size
if ($kernEnd -gt 0xFFFA) { throw ('_KERNEL ends at 0x{0:X4}, past the vectors at $FFFA' -f $kernEnd) }
$xinit = Area '_XINIT'
if ($xinit -and ($xinit.Addr + $xinit.Size) -gt $KernelBase) { throw '_XINIT overflows the fixed bank' }
# crt0 must be linked first: .identity at $C000, the transfer-buffer copy loop in page $C100
# (the library encodes jump targets as low bytes inside that page).
if ((Sym '.identity') -ne 0xC000) { throw ('.identity at 0x{0:X4}, expected 0xC000 (crt0 not linked first?)' -f (Sym '.identity')) }
if ([math]::Floor((Sym '.nmi_draw_list') / 256) -ne 0xC1) { throw '.nmi_draw_list is not in page $C100: transfer-buffer copy loop moved' }
$k0 = Sym '_kernel_xy'; $k1 = Sym '_kxy_done'
if ([math]::Floor($k0 / 256) -ne [math]::Floor(($k1 + 1) / 256)) {
    throw ('Kernel 0x{0:X4}-0x{1:X4} crosses a page' -f $k0, $k1)
}
foreach ($a in $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0x8000 -and $_.Addr -lt 0xC000 }) {
    Write-Host ('BANK area {0} at 0x{1:X4} ({2} bytes)' -f $a.Name, $a.Addr, $a.Size)
}

# ---------------------------------------------------------------- RAM
$zpEnd = (Sym 's__ZP') + (Sym 'l__ZP')
if ($zpEnd -gt 0x100) { throw ('Zero page overflow: _ZP ends at 0x{0:X4}' -f $zpEnd) }
$oseg = Area 'OSEG'; $ovr = Area 'GBDKOVR'
if ($oseg -and ($oseg.Addr + $oseg.Size) -gt 0x10) { throw 'OSEG overflows into GBDKOVR ($10)' }
if ($ovr -and ($ovr.Addr + $ovr.Size) -gt 0x20) { throw 'GBDKOVR overflows into _ZP ($20)' }
$dataStart = Sym 's__DATA'
if ($dataStart -lt 0x0300) { throw ('_DATA starts at 0x{0:X4}, below $0300 (OAM page)' -f $dataStart) }
$ramEndC = Sym 's__HEAP'
$bssEnd = (Sym 's__BSS') + (Sym 'l__BSS')
if ($bssEnd -gt $ramEndC) { $ramEndC = $bssEnd }
$kt = Sym 's__KTRAM'; $ktLen = Sym 'l__KTRAM'
if ($kt -ne $KtramBase -or $ktLen -ne 306) { throw ('_KTRAM at 0x{0:X4} len {1}, expected 0x{2:X4} len 306' -f $kt, $ktLen, $KtramBase) }
if ($ramEndC -gt $kt) { throw ('C RAM (_DATA/_BSS/heap) ends at 0x{0:X4}, overlapping the kernel tables at 0x{1:X4}' -f $ramEndC, $kt) }
if ($kt + $ktLen -gt $RamEnd) { throw 'Kernel tables run past $0800' }
foreach ($t in '_kt_x', '_kt_y', '_kt_lo') {
    $a = Sym $t
    if (($a -band 0xFF) + 101 -gt 0xFF) { throw ('{0} at 0x{1:X4}: lda {0},x crosses a page' -f $t, $a) }
}

# ---------------------------------------------------------------- report
$fixedUsed = [int]($areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0xC000 } | Measure-Object -Property Size -Sum).Sum
Write-Host ('ROM  {0} bytes, mapper 30, PRG {1} x 16 KiB, CHR-RAM, single-screen' -f $rom.Length, $prgBanks)
Write-Host ('FIX  fixed bank $C000-$FFFF: {0} bytes used, code/data end 0x{1:X4}, {2} bytes free below the kernel page; kernel 0x{3:X4}-0x{4:X4} ({5} bytes)' -f `
    $fixedUsed, $fixedEnd, ($KernelBase - $fixedEnd), $kern.Addr, ($kernEnd - 1), $kern.Size)
foreach ($a in $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0xC000 } | Sort-Object Addr) {
    Write-Host ('       {0,-14} 0x{1:X4}  {2,5} bytes' -f $a.Name, $a.Addr, $a.Size)
}
Write-Host ('ZP   0x0000-0x{0:X4} used, {1} bytes free' -f ($zpEnd - 1), (0x100 - $zpEnd))
Write-Host ('RAM  DATA 0x{0:X4}, C RAM end 0x{1:X4}, {2} bytes free below the kernel tables; tables 0x{3:X4}-0x{4:X4}; {5} bytes free at 0x{6:X4}-0x07FF' -f `
    $dataStart, $ramEndC, ($kt - $ramEndC), $kt, ($kt + $ktLen - 1), ($RamEnd - $kt - $ktLen), ($kt + $ktLen))
Write-Host "MAP  $mapPath"
Write-Host "OK   $romPath"
