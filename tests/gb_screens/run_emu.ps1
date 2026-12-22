# run_emu.ps1 - start a fresh headless Gearboy on the standalone non-gameplay screens test ROM,
# run one node test against it, stop it.  Private portable Gearboy copy, MCP port 7796 (the
# renderer tests use 7795; River Raid uses 7777/7790) so instances do not meet.
#
#   .\tests\gb_screens\run_emu.ps1 tests/gb_screens/screens_check.mjs -ScriptArgs gbc -Machine gbc
#   .\tests\gb_screens\run_emu.ps1 tests/gb_screens/screens_check.mjs -ScriptArgs dmg -Machine dmg
#
# Build the test ROM first: .\tests\gb_screens\build_rom.ps1  (output build/gb_screens_impl/screens_test.gb)
# Only the emulator this script started is stopped (by PID).
param(
    [Parameter(Mandatory)][string]$Script,
    [string]$Rom = 'build/gb_screens_impl/screens_test',
    [ValidateSet('gbc', 'dmg')][string]$Machine = 'gbc',
    [int]$Port = 7796,
    [string[]]$ScriptArgs = @()
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root

$gearboy = Join-Path $root 'gearboy'
$portable = Join-Path $root "build\gb_screens_impl\emu\${Machine}_$Port"
New-Item -ItemType Directory -Force $portable | Out-Null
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
if (-not (Test-Path $romAbs)) { throw "ROM not found: $romAbs (build it first: .\tests\gb_screens\build_rom.ps1)" }
$noiAbs = Join-Path $root "$Rom.noi"
$emuArgs = @('--portable', '--headless', '--mcp-http', '--mcp-http-port', "$Port", $romAbs)
if (Test-Path $noiAbs) { $emuArgs += $noiAbs } else { Write-Host "note: $noiAbs not found, symbols will be missing" -ForegroundColor Yellow }

$env:GEARBOY_MCP_URL = "http://127.0.0.1:$Port/mcp"
$env:GB_NOI = $noiAbs
$emu = Start-Process -FilePath (Join-Path $portable 'Gearboy.exe') -WorkingDirectory $portable -WindowStyle Hidden -PassThru -ArgumentList $emuArgs
try {
    Start-Sleep -Seconds 3
    & node tests/gb_screens/mode_probe.mjs $Machine 2>&1 | ForEach-Object { Write-Host $_ }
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
