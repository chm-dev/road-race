<#
.SYNOPSIS
  Build the Road Race NES ROM with GBDK-2020 4.5.0 and our own crt0/NMI.

.DESCRIPTION
  Stage 4: prototype A road (D19) driven live from game state, screen layout L1 with the dashboard and the
  message line (D25, D26 M1 square-pixel dashboard in the user's layout).
  1. python -I tools/nes_road_gen.py gen -> src/nes/gen/* (only with -Gen or when an output is missing;
     the generator reads the Altirra traces for the layout constants, checks src/config.h and takes the dashboard
     units from assets/nes/dashboard/M1_user/runtime.json = tools/dash_relayout.py --runtime, D26), then
     python -I tools/nes_layout_check.py (layout L1, D25: must PASS); python -I tools/nes_skyline_gen.py gen
     (D20: per-terrain mesa / per-city skyline sets -> src/nes/gen/sky_data.s in PRG banks 1-3, sky_tab.s).
  2. Compiles src/*.c, src/nes/*.c (not testpat.c: Stage 2 leftover kept as the font source of the
     generators), src/nes/*.s and src/nes/gen/*.s into build/obj, links roms/road_race.nes with -no-crt
     (src/nes/crt0.s linked FIRST: it fixes the area order), keeps the .noi/.map.
  3. Patches the iNES header to VERTICAL mirroring (two nametables side by side: the road rows need
     445 px, prototype A / FEASIBILITY.md).
  4. Checks what the linker does not: unresolved symbols, ROM size/header (8 PRG banks, fixed code in the last
     one), fixed-bank overflow into the page-aligned tables (_ROADTAB, _SKYTAB) and $FFFA, bank-0 data, the
     skyline data banks 1-3, zero page below the Atari work area $78, RAM, page rules of the kernel.  The .map
     is the source of truth; every number printed comes from it or the .noi.

  GBDK 4.5.0's NES target needs the -mmos6502:nes spelling (-mnes is rejected).
  -Wl-j writes the .noi read by tests/nes_*.mjs; -Wl-m writes the .map.

.PARAMETER Clean
  Delete build/obj and the ROM outputs first.
.PARAMETER Gen
  Regenerate src/nes/gen (tools/nes_road_gen.py gen) before building.
.PARAMETER ChrBank
  Stage 5 step 3 (CHR option 1, user 2026-12-05): 1 (default) = the road band uses CHR-RAM bank 1 (per-leg sprite
  sets, player car sprite); 0 = the pre-step-3 picture (bank 0 only, no car sprite).  -> build/cfg/chr_cfg.inc
  (CHR_BAND_BANK for the asm) and -DCHR_BAND_BANK for C.

.EXAMPLE
  ./build.ps1
  ./build.ps1 -Clean -Gen
#>
[CmdletBinding()]
param(
    [switch]$Clean,
    [switch]$Gen,
    [ValidateSet(0, 1)][int]$ChrBank = 1
)

$ErrorActionPreference = 'Stop'

$repoRoot = $PSScriptRoot
$lcc      = Join-Path $repoRoot 'gbdk\bin\lcc.exe'
$srcRoot  = Join-Path $repoRoot 'src'
$nesSrc   = Join-Path $srcRoot 'nes'
$genSrc   = Join-Path $nesSrc 'gen'
$objDir   = Join-Path $repoRoot 'build\obj'
$romDir   = Join-Path $repoRoot 'roms'
$romPath  = Join-Path $romDir 'road_race.nes'
$noiPath  = Join-Path $romDir 'road_race.noi'
$mapPath  = Join-Path $romDir 'road_race.map'

# ---- fixed layout (docs/NES_RAM_MAP.md); build checks below enforce it ----
$RoadTabBase    = 0xF000   # _ROADTAB: page-aligned TX TC TN VAR T0800 T1400 T9377 (fixed bank)
$SkyTabBase     = 0xFA00   # _SKYTAB: page-aligned YT / YC (D20 skyline rows per kernel line; gen/sky_tab.s)
$FixHiBase      = 0xFB00   # _FIXHI: fixed-bank code after _SKYTAB, up to the vectors $FFFA (Stage 5 step 2, traffic.s)
$RoadInitBase   = 0x8000   # _ROADINIT: PRG bank 0 (the main thread never switches it out): boot VRAM data, dashboard units/tables, city.s
$AtariZp        = 0x78     # Atari work area $78-$E5 used at its own addresses (atari_road.s, road_live.s)
$ExpectPrgBanks = 8        # 128 KiB PRG: bank 0, banks 1-3 skyline/mesa sets (D20, mapped only by sky_up.s), 4 sprite sets + builders, 5 roadside, 6 empty, fixed bank 7
$SkyBanks       = 1, 2, 3  # _CODE_1.._CODE_3: gen/sky_data.s
$SprBank        = 4        # _CODE_4: gen/spr_data.s (per-leg sprite sets, Stage 5 step 3)
$RsBank         = 5        # _CODE_5: gen/spr_rs.s + roadside.s (Stage 5 M2b)
$RamEnd         = 0x0600   # C/asm RAM must end below the dashboard stripe queue $0600-$06EF (dash.s); $0700+ = test mailbox

if (-not (Test-Path $lcc)) { throw "GBDK lcc not found at $lcc" }

if ($Clean) {
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $objDir
    Remove-Item -Force -ErrorAction SilentlyContinue $romPath, $noiPath, $mapPath
}
$genFiles = 'road_data.s', 'road_init.s', 'road_kernel.s', 'road_state.s', 'road_gen.h', 'road_gen.json', 'dash_gen.s',
            'sky_data.s', 'sky_tab.s', 'sky_gen.json', 'spr_data.s', 'spr_tab.s', 'spr_gen.json', 'spr_m2.s', 'spr_m2.json',
            'spr_rs.s', 'spr_rs.json', 'coll_tab.s', 'snd_msg.s', 'snd_tab.s'
if ($Gen -or ($genFiles | Where-Object { -not (Test-Path (Join-Path $genSrc $_)) })) {
    Write-Host 'GEN tools/nes_road_gen.py gen'
    & python -I (Join-Path $repoRoot 'tools\nes_road_gen.py') gen
    if ($LASTEXITCODE -ne 0) { throw 'generator failed' }
    # D20: per-leg mesa / per-city skyline sets (reads road_gen.json: the road set's sky tile)
    Write-Host 'GEN tools/nes_skyline_gen.py gen'
    & python -I (Join-Path $repoRoot 'tools\nes_skyline_gen.py') gen
    if ($LASTEXITCODE -ne 0) { throw 'skyline generator failed' }
    # Stage 5 step 3: per-leg sprite sets for CHR-RAM bank 1 (reads road_init.s: the T8/T9 tiles that must stay blank)
    Write-Host 'GEN tools/nes_sprite_chr.py gen'
    & python -I (Join-Path $repoRoot 'tools\nes_sprite_chr.py') gen
    if ($LASTEXITCODE -ne 0) { throw 'sprite set generator failed' }
    # Stage 5 step 4: collision tables (960 B, bank 5); the reference copy tests/data/coll_tab.s is written by the tool
    # without --out and is checked by tests/host_collision.ps1
    Write-Host 'GEN tools/nes_coll_gen.py --out src/nes/gen'
    & python -I (Join-Path $repoRoot 'tools\nes_coll_gen.py') --out $genSrc
    if ($LASTEXITCODE -ne 0) { throw 'collision table generator failed' }
    # Stage 7: sound converter tables (PRG bank 3), from the reference model tools/nes_sound_render.py
    Write-Host 'GEN tools/nes_sound_gen.py'
    & python -I (Join-Path $repoRoot 'tools\nes_sound_gen.py')
    if ($LASTEXITCODE -ne 0) { throw 'sound table generator failed' }
    # D25: layout L1 must hold on every regeneration (docs/NES_SCREEN_LAYOUT.md)
    $chk = & python -I (Join-Path $repoRoot 'tools\nes_layout_check.py') 2>&1
    $res = $chk | Select-String -Pattern '^RESULT:'
    Write-Host "CHK tools/nes_layout_check.py: $res"
    if ($LASTEXITCODE -ne 0) { $chk | Select-Object -Last 15 | ForEach-Object { Write-Host "    $_" }; throw 'layout check failed' }
}
# zero-page operand check (2026-12-06 road-drift blocker: *sym of a _BSS symbol wrote $A0:$A1)
$zpChk = & python -I (Join-Path $repoRoot 'tools\nes_zp_check.py') 2>&1
Write-Host ('CHK tools/nes_zp_check.py: ' + ($zpChk | Select-Object -First 1))
if ($LASTEXITCODE -ne 0) { $zpChk | Select-Object -First 15 | ForEach-Object { Write-Host "    $_" }; throw 'zero-page operand check failed' }
New-Item -ItemType Directory -Force -Path $objDir, $romDir | Out-Null
Get-ChildItem -Path $objDir -Filter '*.o' -File | Remove-Item -Force   # stale objects of removed files
Remove-Item -Force -ErrorAction SilentlyContinue $romPath, $noiPath, $mapPath

# CHR_BAND_BANK: one switch for the asm (.include "chr_cfg.inc") and C (-D)
$cfgDir = Join-Path $repoRoot 'build\cfg'
New-Item -ItemType Directory -Force -Path $cfgDir | Out-Null
Set-Content -Path (Join-Path $cfgDir 'chr_cfg.inc') -Encoding ascii -Value "CHR_BAND_BANK = $ChrBank"
Write-Host "CFG CHR_BAND_BANK = $ChrBank"
$compileFlags = @('-mmos6502:nes', "-I$srcRoot", '-Wf--opt-code-size', "-Wa-I$cfgDir", "-DCHR_BAND_BANK=$ChrBank")

# crt0 first (area order), then the rest of the runtime, generated asm, then C.
# The kernel follows crt0 directly: its hit-poll loops then sit at a fixed address (they must not cross a page).
$sources = @(
    Get-Item (Join-Path $nesSrc 'crt0.s')
    Get-Item (Join-Path $genSrc 'road_kernel.s')
    Get-ChildItem -Path $nesSrc -Filter '*.s' -File | Where-Object { $_.Name -ne 'crt0.s' -and $_.Name -ne 'snd.s' } | Sort-Object Name
    Get-ChildItem -Path $genSrc -Filter '*.s' -File | Where-Object Name -ne 'road_kernel.s' | Sort-Object Name
    # Stage 7: snd.s has code in _CODE_3 and MUST be linked after gen/sky_data.s: gen/sky_tab.s holds the absolute
    # addresses of the skyline records in banks 1-3 (checked below)
    Get-Item (Join-Path $nesSrc 'snd.s')
    Get-ChildItem -Path $srcRoot -Filter '*.c' -File | Sort-Object Name
    Get-ChildItem -Path $nesSrc -Filter '*.c' -File | Where-Object Name -ne 'testpat.c' | Sort-Object Name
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
    ('-Wl-b_ROADTAB=0x{0:X4}' -f $RoadTabBase)
    ('-Wl-b_SKYTAB=0x{0:X4}' -f $SkyTabBase)
    ('-Wl-b_FIXHI=0x{0:X4}' -f $FixHiBase)
    ('-Wl-b_ROADINIT=0x{0:X4}' -f $RoadInitBase)
    ('-Wm-yo{0}' -f $ExpectPrgBanks)  # makebin: ROM banks (the fixed bank is the last one)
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

# ---------------------------------------------------------------- ROM header / size / mirroring
$rom = [IO.File]::ReadAllBytes($romPath)
if ($rom[0] -ne 0x4E -or $rom[1] -ne 0x45 -or $rom[2] -ne 0x53 -or $rom[3] -ne 0x1A) { throw 'Missing iNES magic' }
$prgBanks = [int]$rom[4]; $chrBanks = [int]$rom[5]
$mapper = (($rom[6] -shr 4) -band 0x0F) -bor ($rom[7] -band 0xF0)
if ($mapper -ne 30) { throw "Mapper $mapper, expected 30 (GBDK UNROM-512)" }
if ($chrBanks -ne 0) { throw "CHR-ROM banks $chrBanks, expected 0 (CHR-RAM)" }
if (($rom[6] -band 0x0F) -ne 0x08) {
    throw ("Header byte 6 low nibble 0x{0:X} before the patch, expected 0x8 (makenes single-screen)" -f ($rom[6] -band 0x0F))
}
$rom[6] = [byte](($rom[6] -band 0xF0) -bor 0x01)      # mapper 30: bits 3,0 = %01 -> vertical mirroring
# NES 2.0 (Stage 5 step 3): declare the 32 KiB CHR-RAM of mapper 30 (CHR bank 1 = the road band); iNES 1.0 has no
# CHR-RAM size field.  Byte 7 bits 2-3 = %10; 8 = mapper hi / submapper 0; 9 = size MSBs 0; 10 = no PRG-RAM;
# 11 = CHR-RAM 64 << 9 = 32 KiB; 12 = NTSC; 13-15 = 0.
if (($rom[7] -band 0x0C) -ne 0) { throw 'Header byte 7 already has NES 2.0 / flag bits' }
$rom[7] = [byte]($rom[7] -bor 0x08)
for ($i = 8; $i -le 15; $i++) { $rom[$i] = 0 }
$rom[11] = 0x09
[IO.File]::WriteAllBytes($romPath, $rom)
if ($prgBanks -ne $ExpectPrgBanks) { throw "PRG banks $prgBanks, expected $ExpectPrgBanks (fixed bank overflow grows the ROM silently)" }
$expectSize = 16 + $prgBanks * 16384
if ($rom.Length -ne $expectSize) { throw "ROM size $($rom.Length), header says $expectSize" }
# mapper 30 fixes the LAST bank at $C000: it must start with crt0's .identity table (bank switching uses it)
$fixOff = 16 + ($prgBanks - 1) * 16384
for ($i = 0; $i -lt 256; $i++) { if ($rom[$fixOff + $i] -ne $i) { throw 'Fixed code is not in the last PRG bank (.identity table missing at its $C000)' } }

# ---------------------------------------------------------------- fixed bank, tables, bank 0
$tab = Area '_ROADTAB'
if (-not $tab -or $tab.Addr -ne $RoadTabBase -or ($tab.Addr -band 0xFF)) { throw '_ROADTAB missing or not on its page' }
$tabEnd = $tab.Addr + $tab.Size
if ($tabEnd -gt $SkyTabBase) { throw ('_ROADTAB ends at 0x{0:X4}, past _SKYTAB 0x{1:X4}' -f $tabEnd, $SkyTabBase) }
$skt = Area '_SKYTAB'
if (-not $skt -or $skt.Addr -ne $SkyTabBase -or ($skt.Addr -band 0xFF)) { throw '_SKYTAB missing or not on its page' }
$sktEnd = $skt.Addr + $skt.Size
if ($sktEnd -gt $FixHiBase) { throw ('_SKYTAB ends at 0x{0:X4}, past _FIXHI 0x{1:X4}' -f $sktEnd, $FixHiBase) }
$fhi = Area '_FIXHI'
$fhiEnd = $FixHiBase
if ($fhi -and $fhi.Size -gt 0) {
    if ($fhi.Addr -ne $FixHiBase) { throw ('_FIXHI at 0x{0:X4}, expected 0x{1:X4}' -f $fhi.Addr, $FixHiBase) }
    $fhiEnd = $fhi.Addr + $fhi.Size
    if ($fhiEnd -gt 0xFFFA) { throw ('_FIXHI ends at 0x{0:X4}, past the vectors at $FFFA' -f $fhiEnd) }
}
$fixed = $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0xC000 -and $_.Addr -lt 0x10000 -and $_.Name -ne '_ROADTAB' -and $_.Name -ne '_SKYTAB' -and $_.Name -ne '_FIXHI' -and $_.Name -notlike 'VECTORS*' }
$fixedEnd = [int]($fixed | ForEach-Object { $_.Addr + $_.Size } | Measure-Object -Maximum).Maximum
if ($fixedEnd -gt $RoadTabBase) {
    throw ('Fixed-bank code/data end 0x{0:X4} runs into _ROADTAB 0x{1:X4}' -f $fixedEnd, $RoadTabBase)
}
$init = Area '_ROADINIT'
if (-not $init -or $init.Addr -ne $RoadInitBase -or ($init.Addr + $init.Size) -gt 0xC000) { throw '_ROADINIT missing or does not fit bank 0' }
$bank0 = $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0x8000 -and $_.Addr -lt 0xC000 }
foreach ($a in $bank0) {
    if ($a.Name -ne '_ROADINIT') { throw "Unexpected area $($a.Name) in bank 0" }
}
# switchable data banks: only _CODE_<b> of $SkyBanks, inside $8000-$BFFF of their bank
$skyUse = @{}
foreach ($a in $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0x10000 }) {
    $b = [int][math]::Floor($a.Addr / 0x10000); $lo = $a.Addr -band 0xFFFF
    if ($a.Name -ne "_CODE_$b" -or ($SkyBanks -notcontains $b -and $b -ne $SprBank -and $b -ne $RsBank -and $b -ne 6)) { throw "Unexpected banked area $($a.Name) at 0x$('{0:X5}' -f $a.Addr)" }
    if ($lo -ne 0x8000 -or $lo + $a.Size -gt 0xC000) { throw "$($a.Name) does not fit bank $b ($('0x{0:X4}' -f $lo), $($a.Size) bytes)" }
    $skyUse[$b] = $a.Size
}
foreach ($b in @($SkyBanks) + $SprBank + $RsBank + 6) { if (-not $skyUse.ContainsKey($b)) { $skyUse[$b] = 0 } }
# Stage 7: the skyline records must sit at the START of banks 1-3, byte for byte (gen/sky_tab.s addresses them
# absolutely; anything linked into _CODE_1.._CODE_3 before gen/sky_data.s would move them without a linker error)
$skyBytes = @{}
$bk = 0
foreach ($line in [IO.File]::ReadLines((Join-Path $genSrc 'sky_data.s'))) {
    if ($line -match '^\s*\.area\s+_CODE_(\d)') { $bk = [int]$Matches[1]; if (-not $skyBytes[$bk]) { $skyBytes[$bk] = [Collections.Generic.List[byte]]::new() } }
    elseif ($line -match '^\s*\.db\s+([0-9A-Fa-fx, ]+)') { foreach ($v in $Matches[1].Split(',')) { $skyBytes[$bk].Add([Convert]::ToByte($v.Trim(), 16)) } }
}
foreach ($b in $SkyBanks) {
    if (-not $skyBytes[$b] -or $skyBytes[$b].Count -eq 0) { throw "sky_data.s: no bytes parsed for bank $b" }
    $off = 16 + $b * 16384
    $want = $skyBytes[$b].ToArray()
    for ($i = 0; $i -lt $want.Length; $i++) {
        if ($rom[$off + $i] -ne $want[$i]) { throw ('Skyline records MOVED: bank {0} differs from gen/sky_data.s at +0x{1:X4} (something is linked into _CODE_{0} before sky_data.s)' -f $b, $i) }
    }
}
Write-Host ('CHK skyline records at the start of banks 1-3: ' + (($SkyBanks | ForEach-Object { 'bank {0} {1} B' -f $_, $skyBytes[$_].Count }) -join ', '))
# Stage 7: bank 3 also holds the sound code (snd.s), entered only through the fixed-bank trampoline _snd_call
$sndEntry = Sym 'snd_entry'
if ($sndEntry -lt 0x38000 -or $sndEntry -ge 0x3C000) { throw ('snd_entry at 0x{0:X5}, not in PRG bank 3' -f $sndEntry) }
foreach ($n in '_snd_call', '_snd_frame_call', '_snd_msg_call') {
    $sndCall = Sym $n
    if ($sndCall -lt 0xC000 -or $sndCall -ge $RoadTabBase) { throw ('{0} at 0x{1:X5}, not in the fixed bank' -f $n, $sndCall) }
}
# Stage 6 step 4c: bank 6 = the map / text bulk code (src/nes/mapscreen.s, gen/map_screen_data.s), entered through the
# _FIXHI trampoline _b6_call (mode table in mapscreen.s).  Bank placement only: no mapper change.
$b6Entry = Sym 'b6_entry'
if ($b6Entry -lt (6 * 0x10000 + 0x8000) -or $b6Entry -ge (6 * 0x10000 + 0xC000)) { throw ('_b6_entry at 0x{0:X5}, not in PRG bank 6' -f $b6Entry) }
$b6Call = Sym '_b6_call'
if ($b6Call -lt $FixHiBase -or $b6Call -ge 0xFFFA) { throw ('_b6_call at 0x{0:X4}, not in _FIXHI' -f $b6Call) }
# Stage 5 M2: asm code in bank 4 (_CODE_4 also holds gen/spr_data.s): the entry must be linked into bank 4 and only be
# reachable through the fixed-bank trampoline (sprites.s _oam_traffic_call, in _FIXHI)
if ($ChrBank -eq 1) {
    $ot = Sym '_oam_traffic'
    if ($ot -lt ($SprBank * 0x10000 + 0x8000) -or $ot -ge ($SprBank * 0x10000 + 0xC000)) { throw ('_oam_traffic at 0x{0:X5}, not in PRG bank {1}' -f $ot, $SprBank) }
    $oc = Sym '_oam_traffic_call'
    if ($oc -lt $FixHiBase -or $oc -ge 0xFFFA) { throw ('_oam_traffic_call at 0x{0:X4}, not in _FIXHI' -f $oc) }
}
# Stage 5 M2b: bank 5 = gen/spr_rs.s + roadside.s.  _rs_place runs in both builds (the logic), the builder is only
# called with -ChrBank 1; both are entered through fixed-bank trampolines in _FIXHI
$rsPairs = @(, @('_rs_place', '_rs_place_call'))
if ($ChrBank -eq 1) { $rsPairs += , @('_oam_roadside', '_oam_roadside_call') }
# Stage 5 step 4: collisions (coll.s, bank 5) in both builds, entered through the _FIXHI trampoline _coll_call
$rsPairs += , @('_coll', '_coll_call')
# Stage 5 step 5: map destination (map.s, bank 5; entry _map_entry through the _FIXHI trampoline _map_call)
$rsPairs += , @('_map_entry', '_map_call')
# Stage 5 step 5 part 2: gas station pump (pump.s, bank 5; _pump_run dispatches mode 0 beep+fill / 1 entry through _pump_call)
$rsPairs += , @('_pump_run', '_pump_call')
foreach ($p in $rsPairs) {
    $in = Sym $p[0]
    if ($in -lt ($RsBank * 0x10000 + 0x8000) -or $in -ge ($RsBank * 0x10000 + 0xC000)) { throw ('{0} at 0x{1:X5}, not in PRG bank {2}' -f $p[0], $in, $RsBank) }
    $tc = Sym $p[1]
    if ($tc -lt $FixHiBase -or $tc -ge 0xFFFA) { throw ('{0} at 0x{1:X4}, not in _FIXHI' -f $p[1], $tc) }
}
# crt0 must be linked first: .identity at $C000, the transfer-buffer copy loop in page $C100
# (the library encodes jump targets as low bytes inside that page).
if ((Sym '.identity') -ne 0xC000) { throw ('.identity at 0x{0:X4}, expected 0xC000 (crt0 not linked first?)' -f (Sym '.identity')) }
if ([math]::Floor((Sym '.nmi_draw_list') / 256) -ne 0xC1) { throw '.nmi_draw_list is not in page $C100: transfer-buffer copy loop moved' }
# kernel timing rules: hit-poll loops in one page; table loads lda abs,y never cross (page-aligned tables)
$k0 = Sym '_rd_kernel'; $kh = Sym '_rdk_hit'
if ([math]::Floor($k0 / 256) -ne [math]::Floor($kh / 256)) { throw ('Kernel hit-poll loops 0x{0:X4}-0x{1:X4} cross a page' -f $k0, $kh) }
foreach ($t in '_rd_TX', '_rd_TC', '_rd_TN', '_rd_var', '_T0800', '_T1400', '_T9377') {
    if ((Sym $t) -band 0xFF) { throw "$t not page-aligned" }
}
$kernBytes = (Sym '_rdk_done') + 1 - $k0

# ---------------------------------------------------------------- RAM
$zpEnd = (Sym 's__ZP') + (Sym 'l__ZP')
if ($zpEnd -gt $AtariZp) { throw ('_ZP ends at 0x{0:X2}, inside the Atari work area $78-$E5 (and $F5-$FB band ends)' -f $zpEnd) }
$oseg = Area 'OSEG'; $ovr = Area 'GBDKOVR'
if ($oseg -and ($oseg.Addr + $oseg.Size) -gt 0x10) { throw 'OSEG overflows into GBDKOVR ($10)' }
if ($ovr -and ($ovr.Addr + $ovr.Size) -gt 0x20) { throw 'GBDKOVR overflows into _ZP ($20)' }
$dataStart = Sym 's__DATA'
if ($dataStart -lt 0x0300) { throw ('_DATA starts at 0x{0:X4}, below $0300 (OAM page)' -f $dataStart) }
$ramEndC = Sym 's__HEAP'
$bssEnd = (Sym 's__BSS') + (Sym 'l__BSS')
if ($bssEnd -gt $ramEndC) { $ramEndC = $bssEnd }
if ($ramEndC -gt $RamEnd) { throw ('RAM overflow: C RAM ends at 0x{0:X4}' -f $ramEndC) }

# ---------------------------------------------------------------- report
$fixedUsed = [int]($areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0xC000 -and $_.Addr -lt 0x10000 } | Measure-Object -Property Size -Sum).Sum
$zpFree = ($AtariZp - $zpEnd) + (0xF5 - 0xE6) + (0x100 - 0xFC)
Write-Host ('ROM  {0} bytes, NES 2.0, mapper 30, PRG {1} x 16 KiB, CHR-RAM 32 KiB, VERTICAL mirroring (patched); -ChrBank {2}' -f $rom.Length, $prgBanks, $ChrBank)
Write-Host ('FIX  fixed bank $C000-$FFFF: {0} bytes used; code/data end 0x{1:X4}, {2} bytes free below _ROADTAB; _ROADTAB 0x{3:X4}-0x{4:X4} ({5} bytes); _SKYTAB 0x{6:X4}-0x{7:X4}; _FIXHI 0x{11:X4}-0x{12:X4}; {8} bytes free to $FFFA ({9} between the tables); kernel {10} bytes' -f `
    $fixedUsed, $fixedEnd, ($RoadTabBase - $fixedEnd), $tab.Addr, ($tabEnd - 1), $tab.Size, $skt.Addr, ($sktEnd - 1), (0xFFFA - $fhiEnd), ($SkyTabBase - $tabEnd), $kernBytes, $FixHiBase, ($fhiEnd - 1))
foreach ($a in $areas | Where-Object { $_.Size -gt 0 -and $_.Addr -ge 0x8000 } | Sort-Object Addr) {
    Write-Host ('       {0,-14} 0x{1:X5}  {2,5} bytes' -f $a.Name, $a.Addr, $a.Size)
}
Write-Host ('BANK0 _ROADINIT {0} bytes ({1} free in bank 0)' -f $init.Size, (0x4000 - $init.Size))
Write-Host ('BANKS skyline/mesa sets (bank 3 + sound): ' + (($SkyBanks | ForEach-Object { 'bank {0} {1} used / {2} free' -f $_, $skyUse[$_], (0x4000 - $skyUse[$_]) }) -join '; ') + ('; bank {0} sprite sets {1} used / {2} free; bank {3} roadside {4} used / {5} free; bank 6 map/text {6} used / {7} free' -f $SprBank, $skyUse[$SprBank], (0x4000 - $skyUse[$SprBank]), $RsBank, $skyUse[$RsBank], (0x4000 - $skyUse[$RsBank]), $skyUse[6], (0x4000 - $skyUse[6])))
if (Test-Path (Join-Path $genSrc 'spr_gen.json')) {
    $sg = Get-Content (Join-Path $genSrc 'spr_gen.json') -Raw | ConvertFrom-Json
    $mx = ($sg.sets.PSObject.Properties.Value | Measure-Object -Property tiles -Maximum).Maximum
    if ($ChrBank -eq 1) {
        Write-Host ('CHR  32 KiB CHR-RAM, banks 0-1 used.  Bank 0: $0000 road 31 + ground copies 133 (pool area unused), $1000 BG 164 + sprite 0 / dash 8 + red fuel marker 4 (tiles 40-43).  Bank 1 (road band): $0000 road 31 + pool 90 + ground copies 133, $1000 {0} free pairs (reserved blank {1}), largest leg set {2} tiles; pool {3} tiles in PRG bank {4}' -f $sg.free_pairs.Count, ($sg.reserved_pairs -join ','), $mx, $sg.pool_tiles, $SprBank)
    } else { Write-Host 'CHR  bank 0 only (-ChrBank 0): no sprite set uploaded, no car sprite' }
}
Write-Host ('ZP   linker 0x0000-0x{0:X2}; Atari work area $78-$E5 + band ends $F5-$FB at their own addresses; {1} ZP bytes free' -f ($zpEnd - 1), $zpFree)
Write-Host ('RAM  DATA 0x{0:X4}, C/asm RAM end 0x{1:X4}: {2} bytes free of $0300-$05FF (dashboard queue $0600-$06EF, test mailbox $0700-$07FF)' -f $dataStart, $ramEndC, ($RamEnd - $ramEndC))
Write-Host "MAP  $mapPath"
Write-Host "OK   $romPath"
