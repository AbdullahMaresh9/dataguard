# Development helper (Windows PowerShell): backend on 127.0.0.1:8765 + Vite dev server on 127.0.0.1:5173.
# Prerequisites: backend\.venv created (see backend\README.md) and `npm ci` at the repo root.
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$Python = Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw "backend\.venv not found. Follow backend\README.md first." }
# Open the printed one-time link (http://127.0.0.1:5173/auth/bootstrap?otp=...) to sign in.
if (-not $env:DG_DEV_ORIGIN) { $env:DG_DEV_ORIGIN = 'http://127.0.0.1:5173' }
$backend = Start-Process -FilePath $Python -ArgumentList '-m', 'app', '--port', '8765', '--no-browser' `
  -WorkingDirectory (Join-Path $Root 'backend') -NoNewWindow -PassThru
try {
  Push-Location $Root
  npm run dev
}
finally {
  Pop-Location
  if (-not $backend.HasExited) { Stop-Process -Id $backend.Id -Force }
}
