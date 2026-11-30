# RivalWatch: start backend (http://127.0.0.1:8000) and frontend (http://localhost:3000) together.
# Usage:  .\start.cmd   (or: powershell -ExecutionPolicy Bypass -File start.ps1)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "First run: creating backend venv..." -ForegroundColor Yellow
    py -3.13 -m venv (Join-Path $root "backend\.venv")
    & $py -m pip install -q -r (Join-Path $root "backend\requirements.txt")
    & $py -m pip install -q -e (Join-Path $root "backend")
    & $py -m playwright install chromium
}
if (-not (Test-Path (Join-Path $root "frontend\node_modules"))) {
    Write-Host "First run: installing frontend packages..." -ForegroundColor Yellow
    Push-Location (Join-Path $root "frontend"); npm install; Pop-Location
}
if (-not (Test-Path (Join-Path $root ".env"))) {
    Write-Host "No .env found - copy .env.example to .env and add GEMINI_API_KEY (extraction stays off until then)." -ForegroundColor Yellow
}

# No --reload: Playwright runs in worker threads and needs the default (Proactor) event loop on Windows.
$backend = Start-Process -FilePath $py -ArgumentList "-m", "uvicorn", "rivalwatch.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory (Join-Path $root "backend") -PassThru -NoNewWindow
$frontend = Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" -WorkingDirectory (Join-Path $root "frontend") -PassThru -NoNewWindow

Write-Host "RivalWatch running - UI http://localhost:3000 - API http://127.0.0.1:8000/docs  (Ctrl+C to stop)" -ForegroundColor Green
try {
    while (-not $backend.HasExited -and -not $frontend.HasExited) { Start-Sleep -Seconds 1 }
} finally {
    foreach ($p in @($backend, $frontend)) {
        if ($p -and -not $p.HasExited) { & taskkill /PID $p.Id /T /F | Out-Null }
    }
}
