# Builds the DataGuard Excel ready-to-run folder + zip for Windows (Phase 9, ADR-035).
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\build_package.ps1 [-OutDir release]
#       [-SkipFrontend] [-SkipScan] [-CertThumbprint <sha1>]
#
# Requires: Python 3.13 (python.org, x64), Node 24 LTS, uv 0.13.x (`py -3.13 -m pip install uv==0.13.10`).
# Output (in -OutDir, default <repo>\release):
#   DataGuardExcel\                      DataGuardExcel.exe + _internal\ (runtime, backend, web\)
#                                        + README.txt + THIRD_PARTY_LICENSES.md
#   DataGuardExcel-<ver>-win-x64.zip     the distribution (contains the DataGuardExcel\ folder)
#   DataGuardExcel-<ver>-win-x64.zip.sha256
#   build-info.json                      version, commit, size, file count, build time, Defender result
# Works in Windows PowerShell 5.1 and PowerShell 7. No network is needed after `npm ci` / `uv pip`.
[CmdletBinding()]
param(
  [string]$OutDir,
  [switch]$SkipFrontend,
  [switch]$SkipScan,
  [string]$CertThumbprint,
  [string]$TimestampUrl = 'http://timestamp.digicert.com'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3.0
$started = Get-Date
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $OutDir) { $OutDir = Join-Path $Root 'release' }
$OutDir = [System.IO.Path]::GetFullPath($OutDir)

function Invoke-Native {
  param([string]$File, [string[]]$Arguments, [string]$WorkDir = $Root)
  Push-Location $WorkDir
  try {
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$File $($Arguments -join ' ') failed with exit code $LASTEXITCODE" }
  }
  finally { Pop-Location }
}

$configPy = Get-Content (Join-Path $Root 'backend\app\core\config.py') -Raw
if ($configPy -notmatch 'APP_VERSION = "([^"]+)"') { throw 'APP_VERSION not found in backend\app\core\config.py' }
$Version = $Matches[1]
$Name = "DataGuardExcel-$Version-win-x64"
Write-Host "== DataGuard Excel $Version -> $OutDir"

# 1. Frontend (offline build, verified to reference no remote resources)
if (-not $SkipFrontend) {
  Invoke-Native 'npm.cmd' @('ci', '--no-audit', '--no-fund')
  Invoke-Native 'npm.cmd' @('run', 'build')
}

# 2. Build environment: runtime + PyInstaller, hash-verified (backend\requirements-build.lock)
$Venv = Join-Path $Root 'backend\.venv-build'
$Py = Join-Path $Venv 'Scripts\python.exe'
if (-not (Test-Path $Py)) {
  Invoke-Native 'uv' @('venv', '--python', '3.13', $Venv)
}
$env:VIRTUAL_ENV = $Venv
Invoke-Native 'uv' @('pip', 'install', '--require-hashes', '-r', (Join-Path $Root 'backend\requirements-build.lock'))
Remove-Item Env:\VIRTUAL_ENV
Invoke-Native $Py @((Join-Path $Root 'scripts\check_offline_dist.py'), (Join-Path $Root 'apps\web\dist'))

# 3. PyInstaller (onedir, console, no UPX) - packaging\DataGuardExcel.spec
$Work = Join-Path $OutDir 'build'
$Pkg = Join-Path $OutDir 'DataGuardExcel'
foreach ($p in @($Work, $Pkg)) { if (Test-Path $p) { Remove-Item $p -Recurse -Force } }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
Invoke-Native $Py @('-m', 'PyInstaller', '--noconfirm', '--clean', '--log-level', 'WARN',
  '--distpath', (Join-Path $Work 'dist'), '--workpath', (Join-Path $Work 'work'),
  (Join-Path $Root 'packaging\DataGuardExcel.spec'))
Move-Item (Join-Path $Work 'dist\DataGuardExcel') $Pkg

# 4. Notices + user readme (UTF-8 with BOM so Notepad shows the Arabic text)
$utf8Bom = New-Object System.Text.UTF8Encoding($true)
$readme = Get-Content (Join-Path $Root 'packaging\README.txt') -Raw -Encoding UTF8
[System.IO.File]::WriteAllText((Join-Path $Pkg 'README.txt'), ($readme -replace "`r?`n", "`r`n"), $utf8Bom)
$notices = (Get-Content (Join-Path $Root 'packaging\NOTICES_HEADER.md') -Raw -Encoding UTF8) +
  (Get-Content (Join-Path $Root 'docs\reports\licenses_runtime.md') -Raw -Encoding UTF8)
[System.IO.File]::WriteAllText((Join-Path $Pkg 'THIRD_PARTY_LICENSES.md'), $notices, $utf8Bom)

$Exe = Join-Path $Pkg 'DataGuardExcel.exe'
if (-not (Test-Path $Exe)) { throw "build produced no $Exe" }

# 5. Optional Authenticode signature (RM-06): certificate in the CurrentUser\My store
$signed = $false
if ($CertThumbprint) {
  $cert = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Thumbprint -eq $CertThumbprint }
  if (-not $cert) { throw "certificate $CertThumbprint not found in Cert:\CurrentUser\My" }
  $sig = Set-AuthenticodeSignature -FilePath $Exe -Certificate $cert -HashAlgorithm SHA256 -TimestampServer $TimestampUrl
  if ($sig.Status -ne 'Valid') { throw "signing failed: $($sig.StatusMessage)" }
  $signed = $true
}

# 6. Defender scan of the folder (no remediation: report only)
$defender = 'skipped'
if (-not $SkipScan) {
  $mp = Join-Path $env:ProgramFiles 'Windows Defender\MpCmdRun.exe'
  if (Test-Path $mp) {
    # Windows PowerShell 5.1 turns redirected native stderr into errors under 'Stop'.
    $ErrorActionPreference = 'Continue'
    $scanLog = & $mp -Scan -ScanType 3 -File $Pkg -DisableRemediation 2>&1 | Out-String
    $ErrorActionPreference = 'Stop'
    switch ($LASTEXITCODE) {
      0 { $defender = 'no threats found' }
      2 { $defender = 'THREATS FOUND'; Write-Host $scanLog }
      default { $defender = "scan error (exit $LASTEXITCODE)"; Write-Host $scanLog }
    }
  }
  else { $defender = 'MpCmdRun.exe not found' }
  Write-Host "Defender: $defender"
  if ($defender -eq 'THREATS FOUND') { throw 'Defender reported threats in the package' }
}

# 7. Zip (top-level DataGuardExcel\ folder; UTF-8 entry names) + checksum
Add-Type -AssemblyName System.IO.Compression.FileSystem
$Zip = Join-Path $OutDir "$Name.zip"
if (Test-Path $Zip) { Remove-Item $Zip -Force }
[System.IO.Compression.ZipFile]::CreateFromDirectory($Pkg, $Zip, [System.IO.Compression.CompressionLevel]::Optimal, $true)
$hash = (Get-FileHash $Zip -Algorithm SHA256).Hash.ToLowerInvariant()
[System.IO.File]::WriteAllText("$Zip.sha256", "$hash  $Name.zip`n")

# 8. Measurements
$files = Get-ChildItem $Pkg -Recurse -File
$bytes = ($files | Measure-Object -Property Length -Sum).Sum
$commit = 'unknown'
try { $commit = (& git -C $Root rev-parse --short HEAD).Trim() } catch { $commit = 'unknown (git not available)' }
$info = [ordered]@{
  version      = $Version
  platform     = 'win-x64'
  commit       = $commit
  python       = (& $Py -c 'import platform; print(platform.python_version())').Trim()
  pyinstaller  = (& $Py -m PyInstaller --version).Trim()
  folderBytes  = $bytes
  folderMb     = [math]::Round($bytes / 1MB, 1)
  files        = $files.Count
  archive      = "$Name.zip"
  archiveMb    = [math]::Round((Get-Item $Zip).Length / 1MB, 1)
  sha256       = $hash
  signed       = $signed
  defender     = $defender
  buildSeconds = [int]((Get-Date) - $started).TotalSeconds
}
$json = $info | ConvertTo-Json
[System.IO.File]::WriteAllText((Join-Path $OutDir 'build-info.json'), $json, (New-Object System.Text.UTF8Encoding($false)))
Write-Host $json
Remove-Item $Work -Recurse -Force
