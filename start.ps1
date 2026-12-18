<#
.SYNOPSIS
    Starts BugHive locally: FastAPI backend on :8000 and Next.js frontend on :3000.
    Press Ctrl+C to stop both.
#>
$ErrorActionPreference = "Stop"

$root = $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$frontendDir = Join-Path $root "frontend"
$nextBin = Join-Path $frontendDir "node_modules\next\dist\bin\next"

$problems = @()
if (-not (Test-Path $python)) {
    $problems += @"
Python virtual environment not found (.venv). From the repo root run:
    py -3.12 -m venv .venv
    .venv\Scripts\python.exe -m pip install -e "backend[dev]"
    .venv\Scripts\python.exe -m playwright install chromium
"@
}
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    $problems += "Node.js not found on PATH. Install Node.js, then run: cd frontend; npm install"
} elseif (-not (Test-Path $nextBin)) {
    $problems += "Frontend dependencies not installed. Run: cd frontend; npm install"
}
if ($problems) {
    $problems | ForEach-Object { Write-Host $_ -ForegroundColor Yellow }
    exit 1
}

if (-not (Get-Command claude -ErrorAction SilentlyContinue) -and
    -not (Get-Command agy -ErrorAction SilentlyContinue)) {
    Write-Warning ("Neither 'claude' nor 'agy' is on PATH. The app will start, but test " +
        "generation and browser runs need one of these CLIs installed and logged in.")
}

function Stop-ProcessTree($proc) {
    if ($proc -and -not $proc.HasExited) {
        & taskkill.exe /PID $proc.Id /T /F *> $null
    }
}

$backend = $null
$frontend = $null
try {
    $backend = Start-Process -FilePath $python -NoNewWindow -PassThru `
        -WorkingDirectory (Join-Path $root "backend") `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--port", "8000"
    $frontend = Start-Process -FilePath "node" -NoNewWindow -PassThru `
        -WorkingDirectory $frontendDir `
        -ArgumentList "`"$nextBin`"", "dev", "--hostname", "127.0.0.1", "--port", "3000"

    Write-Host "Backend:  http://localhost:8000  (API docs at /docs)" -ForegroundColor Green
    Write-Host "Frontend: http://localhost:3000" -ForegroundColor Green
    Write-Host "Press Ctrl+C to stop both." -ForegroundColor Green

    while (-not $backend.HasExited -and -not $frontend.HasExited) {
        Start-Sleep -Milliseconds 500
    }
    Write-Host "One of the servers exited; stopping the other." -ForegroundColor Yellow
}
finally {
    Stop-ProcessTree $backend
    Stop-ProcessTree $frontend
}
