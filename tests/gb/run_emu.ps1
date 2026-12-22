# run_emu.ps1 - start a fresh headless Gearboy on a ROM, run one node test against it, stop it.
#
#   .\tests\gb\run_emu.ps1 tests/gb/driving_shot.mjs -ScriptArgs gbc_120,120 -Machine gbc
#   .\tests\gb\run_emu.ps1 tests/gb/driving_shot.mjs -ScriptArgs dmg_120,120 -Machine dmg
#   .\tests\gb\run_emu.ps1 tests/gb/profile_play.mjs -ScriptArgs 30,120
#   .\tests\gb\run_emu.ps1 tests/gb/proto_check.mjs -Machine dmg -Rom roms/road_race
#
# -Rom is the path below the repo root without ".gb" (default roms/road_race); the .noi next to it is
# passed to Gearboy and GB_NOI is set.  -Machine gbc|dmg picks how a dual ($80) ROM boots: a PRIVATE
# portable Gearboy copy under build/gb_scaffold/emu/<machine>_<port>/ gets ForceDMG = true|false.
# (gearboy/config.ini is read only as a template; the shared file is never edited, so parallel test
# runs cannot disturb each other.)  ColorCorrection is switched off in that private copy so
# screenshots have predictable colours.  A DMG-only ROM needs -Machine dmg; a GBC-only ROM -Machine gbc.
#
# Only the emulator this script started is stopped (by PID): other agents may run their own Gearboy.
# The MCP port defaults to 7795 (River Raid's scripts use 7777 / 7790) so instances do not meet.
# The script runs tests/gb/mode_probe.mjs first and skips the test if the booted machine is not the
# expected one.  Extra arguments for the node script go after -ScriptArgs (comma separated).
param(
    [Parameter(Mandatory)][string]$Script,
    [string]$Rom = 'roms/road_race',
    [ValidateSet('gbc', 'dmg')][string]$Machine = 'gbc',
    [int]$Port = 7795,
    [string[]]$ScriptArgs = @()
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root

$gearboy = Join-Path $root 'gearboy'
$portable = Join-Path $root "build\gb_scaffold\emu\${Machine}_$Port"
New-Item -ItemType Directory -Force $portable | Out-Null
# private portable runtime: exe + DLL + config template, refreshed when the shared files change
foreach ($f in 'Gearboy.exe', 'SDL3.dll', 'gamecontrollerdb.txt') {
    $src = Join-Path $gearboy $f
    $dst = Join-Path $portable $f
    if (-not (Test-Path $dst) -or ((Get-Item $src).LastWriteTimeUtc -gt (Get-Item $dst).LastWriteTimeUtc)) {
        Copy-Item $src $dst -Force
    }
}
$force = if ($Machine -eq 'dmg') { 'true' } else { 'false' }
(Get-Content (Join-Path $gearboy 'config.ini') -Raw) `
    -replace 'ForceDMG = \w+', "ForceDMG = $force" `
    -replace 'ColorCorrection = \w+', 'ColorCorrection = false' |
    Set-Content (Join-Path $portable 'config.ini') -NoNewline

$romAbs = Join-Path $root "$Rom.gb"
if (-not (Test-Path $romAbs)) { throw "ROM not found: $romAbs (build it first, e.g. .\build_gbc.ps1)" }
# GB builds publish their side files as <name>_gb.noi / <name>_gb.map (the NES roms/road_race.noi
# is never touched by the GB build); fall back to <name>.noi only for older scratch ROMs.
$noiAbs = Join-Path $root "${Rom}_gb.noi"
if (-not (Test-Path $noiAbs)) { $noiAbs = Join-Path $root "$Rom.noi" }
$emuArgs = @('--portable', '--headless', '--mcp-http', '--mcp-http-port', "$Port", $romAbs)
if (Test-Path $noiAbs) { $emuArgs += $noiAbs } else { Write-Host "note: $noiAbs not found, symbols will be missing" -ForegroundColor Yellow }

$env:GEARBOY_MCP_URL = "http://127.0.0.1:$Port/mcp"
$env:GB_NOI = $noiAbs
$emu = Start-Process -FilePath (Join-Path $portable 'Gearboy.exe') -WorkingDirectory $portable -WindowStyle Hidden -PassThru -ArgumentList $emuArgs
try {
    Start-Sleep -Seconds 3
    & node tests/gb/mode_probe.mjs $Machine 2>&1 | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "mode_probe failed for $Rom on $Machine; test not run" -ForegroundColor Red
        exit 1
    }
    $nodeArgs = @($Script) + $ScriptArgs
    & node @nodeArgs 2>&1 | ForEach-Object { Write-Host $_ }
    $code = $LASTEXITCODE
    exit $code
} finally {
    Stop-Process -Id $emu.Id -Force -ErrorAction SilentlyContinue
    Remove-Item Env:GEARBOY_MCP_URL -ErrorAction SilentlyContinue
    Remove-Item Env:GB_NOI -ErrorAction SilentlyContinue
}
