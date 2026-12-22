# build_gbc.ps1 - Road Race Game Boy / Game Boy Color build (GBDK-2020 sm83) + checks.
#
#   .\build_gbc.ps1                         # dual ROM (GBC + DMG): roms/road_race.gb
#   .\build_gbc.ps1 -Dmg                    # DMG-only ROM, no CGB flag
#   .\build_gbc.ps1 -GbcOnly                # GBC-only ROM, header $C0
#   .\build_gbc.ps1 -Name road_race_base -Define GB_NO_FAST      # measurement build (GBC single speed)
#   .\build_gbc.ps1 -Sources src/gb/main.c,src/gb/render.c      # custom source list
#   .\build_gbc.ps1 -Banks 16               # power of two, default 8 = 128 KiB
#   .\build_gbc.ps1 -RequireSymbols _main,_gb_frame_counter,_g_tab_base
#
# OWNS: the default source list below: the platform (src/gb/main.c, render.c, gb_platform.c),
# the game modules it calls (src/gb/game/{road,speed,state,tables_road}.c) and the generated
# renderer data (src/gb/gen/gb_render_data.c, gb_render_b1.c..b7.c; regenerate with
# `python -I -B tools/gb_render_gen.py`).  Object files go to build/gb_scaffold/obj.
#
# Link: MBC5+RAM+BATTERY ($0147 = $1B), 8 KB SRAM (-Wl-ya1, $0149 = $02), -Wl-yo<Banks> banks.
# Header CGB flag: dual -Wm-yc ($80), -GbcOnly -Wm-yC ($C0), -Dmg none.  Title ROADRACE.
# -Dmg compiles with PLATFORM_DMG; dual with PLATFORM_DMG + PLATFORM_DUAL; -GbcOnly with
# PLATFORM_GBC_ONLY (render_fast keys its GBC-only fast path on !PLATFORM_DMG && !PLATFORM_DUAL,
# the other sources use PLATFORM_GBC_ONLY to drop DMG-only paths).
#
# The link goes to build/gb_scaffold/link/<Name>.gb and the results are published as
#   roms/<Name>.gb  +  roms/<Name>_gb.noi  +  roms/<Name>_gb.map
# The NES build's artifacts (roms/road_race.nes/.noi/.map) are never touched.
#
# After the link the script fails the build unless:
#   - the file is exactly Banks * 16 KiB;
#   - header $0143 is $80 (dual) / $C0 (GBC-only) / no CGB flag (DMG), $0147 = $1B,
#     $0149 = $02 (8 KB SRAM), $0148 is the size code for Banks, $014D checksum is valid;
#   - every .map area sits inside its window (bank 0 $0000-$3FFF, bank n $4000-$7FFF
#     in a bank < Banks, WRAM $C000-$DFFF, HRAM $FF80-$FFFE).  The GB linker does NOT
#     fail on bank overflow; the .map is the source of truth (AGENTS.md rule 5);
#   - the WRAM areas do not overlap the renderer's double-buffered render banks reserved at
#     $D000-$D7FF (src/gb/render.c __at(0xD000) g_rbank_mem[2048]); the stack has $D800-$DFFF;
#   - the .noi exists and contains the required symbols (default _main, _gb_frame_counter,
#     _g_tab_base).
# It prints every area, free space per ROM bank / WRAM / HRAM, and the required symbols.
param(
    [string[]]$Sources = @(
        'src/gb/main.c', 'src/gb/render.c', 'src/gb/render_fast.c', 'src/gb/gb_platform.c',
        'src/gb/gb_platform_vbl.c', 'src/gb/gb_game_main.c', 'src/gb/gb_vblank.c',
        'src/gb/gb_spr_upload.c', 'src/gb/gbsound.c', 'src/gb/screens.c', 'src/gb/screen_plat.c',
        'src/gb/screen_dash.c',
        'src/gb/game/flow.c', 'src/gb/game/race.c', 'src/gb/game/map.c', 'src/gb/game/standings.c',
        'src/gb/game/tables_flow.c', 'src/gb/game/input.c', 'src/gb/game/message.c',
        'src/gb/game/road.c', 'src/gb/game/speed.c', 'src/gb/game/city.c', 'src/gb/game/steer.c',
        'src/gb/game/traffic.c', 'src/gb/game/dials.c', 'src/gb/game/pump.c', 'src/gb/game/collision.c',
        'src/gb/game/collide.c', 'src/gb/game/roadside_place.c', 'src/gb/game/drive_frame.c',
        'src/gb/game/tables_road.c', 'src/gb/game/tables_drive.c', 'src/gb/game/state.c',
        'src/gb/game/sound.c', 'src/gb/game/sound_state.c', 'src/gb/game/sound_tables_state.c',
        'src/gb/game/sprites.c',
        'src/gb/gen/gb_render_data.c', 'src/gb/gen/gb_render_b1.c', 'src/gb/gen/gb_render_b2.c',
        'src/gb/gen/gb_render_b3.c', 'src/gb/gen/gb_render_b4.c', 'src/gb/gen/gb_render_b5.c',
        'src/gb/gen/gb_render_b6.c', 'src/gb/gen/gb_render_b7.c',
        'src/gb/gen/screen_data.c', 'src/gb/gen/screen_pat.c', 'src/gb/gen/screen_dash_data.c',
        'src/gb/gen/spr_pool.c', 'src/gb/gen/spr_gfx.c', 'src/gb/gen/spr_coll.c',
        'src/gb/gen/gb_boot_state.c'
    ),
    [string]$Name = 'road_race',
    [int]$Banks = 16,
    [string[]]$RequireSymbols = @('_main', '_gb_frame_counter', '_g_tab_base', '_g_spr_oam', '_g_stand_records'),
    [switch]$Dmg,               # DMG-only ROM: no CGB flag, PLATFORM_DMG
    [switch]$GbcOnly,           # GBC-only ROM: CGB flag $C0, no PLATFORM_* defines
    [switch]$ProfExport,        # add -DPROF_EXPORT_STATICS (for profiled builds)
    [string[]]$Define = @()     # extra -D flags, e.g. GB_NO_FAST
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if ($Dmg -and $GbcOnly) { throw 'choose one of -Dmg or -GbcOnly (the default is the dual ROM)' }
if ($Banks -lt 2 -or $Banks -gt 512 -or (($Banks -band ($Banks - 1)) -ne 0)) {
    throw "-Banks must be a power of two between 2 and 512 (got $Banks)"
}
$title = 'ROADRACE'
$dual = -not $Dmg -and -not $GbcOnly
$lcc = Join-Path $PSScriptRoot 'gbdk\bin\lcc.exe'
$objDir = Join-Path $PSScriptRoot 'build\gb_scaffold\obj'
$linkDir = Join-Path $PSScriptRoot 'build\gb_scaffold\link'
$outDir = Join-Path $PSScriptRoot 'roms'
New-Item -ItemType Directory -Force $objDir, $linkDir, $outDir | Out-Null
$linkRom = Join-Path $linkDir "$Name.gb"
$rom = Join-Path $outDir "$Name.gb"
$sideNoi = Join-Path $outDir "${Name}_gb.noi"
$sideMap = Join-Path $outDir "${Name}_gb.map"
# renderer double-buffered render banks (__at(0xD000) g_rbank_mem[2048]); stack grows down from $E000
$reservedWramLo = 0xD000
$reservedWramHi = 0xD800

$failures = New-Object System.Collections.Generic.List[string]
function Fail([string]$msg) { $failures.Add($msg); Write-Host "  FAIL  $msg" -ForegroundColor Red }
function Pass([string]$msg) { Write-Host "  ok    $msg" }

# ---- compile ----
$objs = @()
$names = @{}
foreach ($src in $Sources) {
    $rel = $src -replace '\\', '/'
    if ($rel -notmatch '^src/(.+)\.[^./]+$') { throw "source must live under src/ (got $src)" }
    $objName = ($Matches[1] -replace '/', '_') + '.o'
    if ($names.ContainsKey($objName)) { throw "object name clash for $src and $($names[$objName])" }
    $names[$objName] = $src
    $obj = Join-Path $objDir $objName
    $a = @('-msm83:gb', '-Isrc')
    if ($Dmg) { $a += '-DPLATFORM_DMG' }
    elseif ($dual) { $a += '-DPLATFORM_DMG', '-DPLATFORM_DUAL' }
    if ($GbcOnly) { $a += '-DPLATFORM_GBC_ONLY' }
if ($ProfExport) { $a += '-DPROF_EXPORT_STATICS' }
    foreach ($d in $Define) { $a += "-D$d" }
    $a += @('-c', '-o', $obj, $src)
    & $lcc @a
    if ($LASTEXITCODE -ne 0) { Write-Host "compile failed: $src" -ForegroundColor Red; exit 1 }
    $objs += $obj
}

# ---- link (scratch dir; the NES roms/road_race.noi/.map are never touched) ----
$l = @('-msm83:gb', '-Wl-j', '-Wl-m', '-Wl-yt0x1B', '-Wl-ya1', "-Wl-yo$Banks") +
     $(if ($Dmg) { @() } elseif ($dual) { @('-Wm-yc') } else { @('-Wm-yC') }) +
     @("-Wm-yn$title", '-o', $linkRom) + $objs
& $lcc @l
if ($LASTEXITCODE -ne 0) { Write-Host 'link failed' -ForegroundColor Red; exit 1 }
$linkMap = [IO.Path]::ChangeExtension($linkRom, '.map')
$linkNoi = [IO.Path]::ChangeExtension($linkRom, '.noi')
if (-not (Test-Path $linkRom)) { Write-Host 'link produced no ROM' -ForegroundColor Red; exit 1 }
Copy-Item $linkRom $rom -Force
if (Test-Path $linkMap) { Copy-Item $linkMap $sideMap -Force }
if (Test-Path $linkNoi) { Copy-Item $linkNoi $sideNoi -Force }

# ---- checks ----
Write-Host "Checks for $rom ($(if ($dual) { 'dual GBC+DMG' } elseif ($Dmg) { 'DMG only' } else { 'GBC only' }), $Banks banks)"
$bytes = [IO.File]::ReadAllBytes($rom)

if ($bytes.Length -eq $Banks * 16384) { Pass "size $($bytes.Length) bytes = $Banks banks" }
else { Fail "size $($bytes.Length) bytes, expected $($Banks * 16384)" }

if ($Dmg) {
    if (($bytes[0x143] -band 0x80) -eq 0) { Pass ('header $0143 = ${0:X2} (no CGB flag)' -f $bytes[0x143]) }
    else { Fail ('header $0143 = ${0:X2}, expected no CGB flag' -f $bytes[0x143]) }
} elseif ($dual) {
    if ($bytes[0x143] -eq 0x80) { Pass 'header $0143 = $80 (GBC and DMG)' }
    else { Fail ('header $0143 = ${0:X2}, expected $80 (GBC and DMG)' -f $bytes[0x143]) }
} elseif ($bytes[0x143] -eq 0xC0) { Pass 'header $0143 = $C0 (CGB only)' }
else { Fail ('header $0143 = ${0:X2}, expected $C0 (CGB only)' -f $bytes[0x143]) }

if ($bytes[0x147] -eq 0x1B) { Pass 'header $0147 = $1B (MBC5+RAM+BATTERY)' }
else { Fail ('header $0147 = ${0:X2}, expected $1B (MBC5+RAM+BATTERY)' -f $bytes[0x147]) }

if ($bytes[0x149] -eq 0x02) { Pass 'header $0149 = $02 (8 KB SRAM)' }
else { Fail ('header $0149 = ${0:X2}, expected $02 (8 KB SRAM)' -f $bytes[0x149]) }

# ROM size code: 0 = 32 KB (2 banks), 1 = 64 KB, 2 = 128 KB ...
$sizeCode = [int][Math]::Log($Banks / 2, 2)
if ($bytes[0x148] -eq $sizeCode) { Pass ('header $0148 = ${0:X2} ({1} banks)' -f $bytes[0x148], $Banks) }
else { Fail ('header $0148 = ${0:X2}, expected ${1:X2} for {2} banks' -f $bytes[0x148], $sizeCode, $Banks) }

$sum = 0
for ($i = 0x134; $i -le 0x14C; $i++) { $sum = ($sum - $bytes[$i] - 1) -band 0xFF }
if ($sum -eq $bytes[0x14D]) { Pass ('header checksum $014D = ${0:X2}' -f $sum) }
else { Fail ('header checksum $014D = ${0:X2}, computed ${1:X2}' -f $bytes[0x14D], $sum) }

# .map: "<area> <addr 8 hex> <size 8 hex> = ..."; addr = bank << 16 | offset.
$map = $linkMap
if (-not (Test-Path $map)) { Fail "missing $map (link with -Wl-m)" }
else {
    $rx = '^(_\w+)\s+([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{8})\s+='
    $report = @()
    $badAreas = 0
    $bankUsed = @{}; $bankEnd = @{}
    $wramUsed = 0; $wramEnd = 0; $wramTop = 0; $hramUsed = 0; $hramEnd = 0
    $sramUsed = 0; $sramEnd = 0
    $wramReservedHit = $false
    foreach ($line in Get-Content $map) {
        if ($line -notmatch $rx) { continue }
        $area = $Matches[1]
        if ($area -like '_HEADER*' -or $area -like '_CABS*' -or $area -like '_DABS*') { continue }
        $addr = [Convert]::ToInt32($Matches[2], 16)
        $size = [Convert]::ToInt32($Matches[3], 16)
        if ($size -eq 0) { continue }
        $bank = $addr -shr 16
        $off = $addr -band 0xFFFF
        $end = $off + $size
        if ($area -eq '_HRAM') {
            $ok = ($off -ge 0xFF80) -and ($end -le 0xFFFF)
            $win = 'HRAM $FF80-$FFFE'
            $hramUsed += $size; if ($end -gt $hramEnd) { $hramEnd = $end }
        } elseif (($bank -eq 0) -and ($off -ge 0xA000) -and ($end -le 0xC000)) {
            $ok = $true
            $win = 'SRAM $A000-$BFFF'
            $sramUsed += $size; if ($end -gt $sramEnd) { $sramEnd = $end }
        } elseif ($area -match '^_(DATA|BSS|INITIALIZED|HEAP)') {
            $ok = ($off -ge 0xC000) -and ($end -le 0xE000)
            $win = 'WRAM $C000-$DFFF'
            if ($off -lt $reservedWramHi -and $end -gt $reservedWramLo) { $wramReservedHit = $true }
            $wramUsed += $size; if ($end -gt $wramEnd) { $wramEnd = $end }; if ($end -gt $wramTop) { $wramTop = $end }
        } elseif ($bank -eq 0) {
            $ok = ($off -lt 0x4000) -and ($end -le 0x4000)
            $win = 'bank 0 $0000-$3FFF'
            if (-not $bankUsed.ContainsKey(0)) { $bankUsed[0] = 0; $bankEnd[0] = 0 }
            $bankUsed[0] += $size; if ($end -gt $bankEnd[0]) { $bankEnd[0] = $end }
        } else {
            $ok = ($bank -lt $Banks) -and ($off -ge 0x4000) -and ($end -le 0x8000)
            $win = "bank $bank `$4000-`$7FFF"
            if (-not $bankUsed.ContainsKey($bank)) { $bankUsed[$bank] = 0; $bankEnd[$bank] = 0 }
            $bankUsed[$bank] += $size; if ($end -gt $bankEnd[$bank]) { $bankEnd[$bank] = $end }
        }
        $line2 = '{0,-14} bank {1} ${2:X4}-${3:X4} ({4} bytes)' -f $area, $bank, $off, ($end - 1), $size
        if ($ok) { $report += $line2 } else { $badAreas++; Fail "$line2 outside $win" }
    }
    if ($badAreas -eq 0) { Pass 'every map area is inside its window' }
    $report | ForEach-Object { Write-Host "          $_" }
    if ($wramReservedHit) { Fail "WRAM areas overlap the reserved render banks `$D000-`$D7FF (__at g_rbank_mem in src/gb/render.c)" }
    elseif ($wramTop -gt 0xCE00) { Fail ('WRAM areas end at ${0:X4}, overlapping the OAM DMA page $CE00-$CE9F (__at g_spr_oam in src/gb/game/sprites.c)' -f ($wramTop - 1)) }
    else { Pass ('WRAM areas end at ${0:X4}, below the OAM DMA page $CE00-$CE9F and the reserved render banks $D000-$D7FF (2048 B; stack has $D800-$DFFF)' -f ($wramTop - 1)) }

    Write-Host '  ROM banks:'
    for ($b = 0; $b -lt $Banks; $b++) {
        $used = if ($bankUsed.ContainsKey($b)) { $bankUsed[$b] } else { 0 }
        $base = if ($b -eq 0) { 0 } else { 0x4000 }
        $limit = if ($b -eq 0) { 0x4000 } else { 0x8000 }
        $top = if ($bankEnd.ContainsKey($b)) { $bankEnd[$b] } else { $base }
        $free = $limit - $top
        if ($b -eq 0) {
            Write-Host ('    bank 0: used {0,5} B in areas, top of used ${1:X4}, free ${2:X4}-${3:X4} = {4} B' -f $used, ($top - 1), $top, ($limit - 1), $free)
        } else {
            Write-Host ('    bank {0}: used {1,5} B in areas, top of used {2}, free {3} B' -f $b, $used, $(if ($bankEnd.ContainsKey($b)) { '${0:X4}' -f ($top - 1) } else { '(empty)' }), $free)
        }
    }
    Write-Host ('  WRAM `$C000-`$DFFF: areas use {0} B, top of used {1}, reserved render banks $D000-$D7FF (2048 B), stack grows down from `$E000' -f $wramUsed, $(if ($wramEnd -gt 0) { '${0:X4}' -f ($wramEnd - 1) } else { '(empty)' }))
    $hramFree = 0xFFFF - $hramEnd
    Write-Host ('  HRAM `$FF80-`$FFFE: used {0} B, top of used {1}, free {2} B (no HRAM render table; the ISR reads g_tab_base)' -f $hramUsed, $(if ($hramEnd -gt 0) { '${0:X4}' -f ($hramEnd - 1) } else { '(empty)' }), $hramFree)
}

$noi = $linkNoi
if (-not (Test-Path $noi)) { Fail "missing $noi (link with -Wl-j)" }
else {
    $noiText = Get-Content $noi -Raw
    foreach ($sym in $RequireSymbols) {
        if ($noiText -match "DEF $([regex]::Escape($sym))\s+0x([0-9A-Fa-f]+)") {
            Pass ("symbol {0} in .noi at 0x{1}" -f $sym, $Matches[1])
        } else { Fail "symbol $sym missing from .noi" }
    }
    if ($noiText -match 'DEF _g_spr_oam\s+0x([0-9A-Fa-f]+)') {
        if ([Convert]::ToInt32($Matches[1], 16) -eq 0xCE00) { Pass 'g_spr_oam (OAM DMA source) at $CE00 (256-byte aligned page)' }
        else { Fail ("g_spr_oam at 0x{0}, expected 0xCE00 (page-aligned OAM DMA source)" -f $Matches[1]) }
    }
    if ($noiText -match 'DEF _g_stand_records\s+0x([0-9A-Fa-f]+)') {
        $sa = [Convert]::ToInt32($Matches[1], 16)
        if ($sa -ge 0xA000 -and $sa -lt 0xC000) { Pass ("g_stand_records in SRAM at 0x{0:X4}" -f $sa) }
        else { Fail ("g_stand_records at 0x{0:X4}, expected SRAM `$A000-`$BFFF" -f $sa) }
    }
}

if ($failures.Count -gt 0) {
    Write-Host "$($failures.Count) check(s) failed" -ForegroundColor Red
    exit 1
}
Write-Host "Built $rom (side files: $([IO.Path]::GetFileName($sideNoi)), $([IO.Path]::GetFileName($sideMap)))" -ForegroundColor Green
