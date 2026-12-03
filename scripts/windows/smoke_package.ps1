# Windows smoke test of the ready-to-run package (Phase 9 exit criteria).
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\smoke_package.ps1 [-Package <zip|folder>]
#       [-Fixtures <dir>] [-Work <dir>] [-AllowNetwork]
#
# 1. Extracts the zip into a folder whose path contains Arabic characters and spaces
#    (scripts\package_smoke.py --place-only).
# 2. Offline (test J): blocks all outbound traffic of that DataGuardExcel.exe in Windows Firewall
#    (needs an elevated shell; loopback is not filtered). Without elevation the run continues and
#    build-info records "offline": "not enforced".
# 3. Runs scripts\package_smoke.py: launch, sign-in link, import -> edit -> save -> export,
#    LOCALAPPDATA data folder, loopback-only sockets, second launch hands over, Ctrl+Break (the same
#    console handler as closing the window) stops the server and cleans up, restart keeps the data,
#    in-app stop.
# Manual (not automatable on a runner): double-click the exe in Explorer -> the default browser
# opens; close the console window with the X button -> the server stops (see PHASE9_REPORT.md).
[CmdletBinding()]
param(
  [string]$Package,
  [string]$Fixtures,
  [string]$Work,
  [switch]$AllowNetwork
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3.0
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Py = Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $Py)) { throw 'backend\.venv not found (scripts\windows\setup.ps1)' }
if (-not $Package) {
  $Package = (Get-ChildItem (Join-Path $Root 'release') -Filter 'DataGuardExcel-*-win-x64.zip' |
      Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
}
if (-not $Package -or -not (Test-Path $Package)) { throw 'package zip not found (run build_package.ps1)' }
if (-not $Work) { $Work = Join-Path $env:TEMP 'dg-package-smoke' }
if (-not $Fixtures) {
  $Fixtures = Join-Path $env:TEMP 'dg-fixtures'
  & $Py (Join-Path $Root 'scripts\gen_fixtures.py') $Fixtures
  if ($LASTEXITCODE -ne 0) { throw 'fixture generation failed' }
}
$Smoke = Join-Path $Root 'scripts\package_smoke.py'
$Report = Join-Path (Split-Path $Package) 'smoke-report.json'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$placed = & $Py $Smoke --package $Package --fixtures $Fixtures --work $Work --place-only
if ($LASTEXITCODE -ne 0) { throw "placing the package failed: $placed" }
$Exe = ($placed | ConvertFrom-Json).exe
Write-Host "Package placed: $Exe"

$ruleName = 'DataGuardExcel smoke - block outbound'
$offline = 'not enforced'
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $AllowNetwork) {
  if ($isAdmin) {
    Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName $ruleName -Direction Outbound -Program $Exe -Action Block | Out-Null
    $offline = 'outbound blocked by Windows Firewall'
  }
  else { Write-Warning 'not elevated: the offline firewall rule was not added' }
}
Write-Host "Offline: $offline"

try {
  & $Py $Smoke --package $Package --fixtures $Fixtures --work $Work --placed --zip $Package --report $Report
  $code = $LASTEXITCODE
}
finally {
  if ($isAdmin) { Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule }
}
if (Test-Path $Report) {
  $r = Get-Content $Report -Raw -Encoding UTF8 | ConvertFrom-Json
  $r | Add-Member -NotePropertyName offline -NotePropertyValue $offline -Force
  [System.IO.File]::WriteAllText($Report, ($r | ConvertTo-Json -Depth 6), (New-Object System.Text.UTF8Encoding($false)))
}
if ($code -ne 0) { throw "package smoke failed (exit $code)" }
Write-Host 'PACKAGE SMOKE PASSED'
