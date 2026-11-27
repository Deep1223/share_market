param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$pythonWindowless = Join-Path $projectRoot '.venv\Scripts\pythonw.exe'
$address = 'http://127.0.0.1:8000'
if (-not (Test-Path -LiteralPath $pythonWindowless)) { throw 'Python environment missing. Run setup.bat first.' }
if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'web\dist\index.html'))) {
    throw 'UI build missing. Run build_ui.bat once, then start.bat.'
}
$automationFolder = Join-Path $(if ($env:CANDLECAST_MODELS_DIR) { $env:CANDLECAST_MODELS_DIR } else { Join-Path $projectRoot 'models' }) 'autopilot'
New-Item -ItemType Directory -Path $automationFolder -Force | Out-Null
function Test-CandleCast {
    try {
        $health = Invoke-RestMethod -Uri "$address/healthz" -TimeoutSec 2
        if ($health.status -ne 'ok') { return $false }
        $schema = Invoke-RestMethod -Uri "$address/openapi.json" -TimeoutSec 2
        return $schema.info.title -eq 'candlecast'
    } catch { return $false }
}
$launchLock = $null
try {
    try {
        $launchLock = [IO.File]::Open((Join-Path $automationFolder 'launcher.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    } catch { throw 'Another start command is already running. Wait for it to finish.' }
    # This is the normal worker-enabled launch. Existing pause and broker settings are preserved.
    $env:CANDLECAST_PREVIEW = '0'
    Start-Process -FilePath $pythonWindowless -ArgumentList '-m', 'app.autopilot_service' -WorkingDirectory $projectRoot -WindowStyle Hidden
    if (Test-CandleCast) {
        Write-Host "CandleCast is already running: $address"
    } else {
        $listener = Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue
        if ($listener) { throw 'Port 8000 is occupied but CandleCast is not healthy. Check the running server before starting another.' }
        $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
        $stdoutPath = Join-Path $automationFolder "server-$stamp.log"
        $stderrPath = Join-Path $automationFolder "server-$stamp-error.log"
        $serverProcess = Start-Process -FilePath $pythonWindowless -ArgumentList '-m', 'uvicorn', 'app.server:app', '--host', '127.0.0.1', '--port', '8000' -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath -PassThru
        [ordered]@{ pid = $serverProcess.Id; address = $address; stdout = $stdoutPath; stderr = $stderrPath; at = [DateTime]::UtcNow.ToString('o') } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $automationFolder 'launcher.json') -Encoding UTF8
        $ready = $false
        for ($attempt = 0; $attempt -lt 30; $attempt++) {
            if (Test-CandleCast) { $ready = $true; break }
            if ($serverProcess.HasExited) { break }
            Start-Sleep -Milliseconds 500
        }
        if (-not $ready) { throw "Server did not become ready. Check $stderrPath" }
        Write-Host "CandleCast started: $address"
    }
    Write-Host 'Live feed, model recorder, research, scoring, backup and daily-report workers start automatically.'
    Write-Host 'MT5 must be connected for fresh market data. You can close this terminal; the server stays running.'
    if (-not $NoBrowser) { Start-Process $address -WindowStyle Hidden }
} finally {
    if ($launchLock) { $launchLock.Dispose() }
}
