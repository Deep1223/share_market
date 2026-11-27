param([ValidateSet('Install', 'Uninstall', 'Status')][string]$Action = 'Status')
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$pythonWindowless = Join-Path $projectRoot '.venv\Scripts\pythonw.exe'
$startupFolder = [Environment]::GetFolderPath('Startup')
if (-not $startupFolder) { throw 'The current user has no Windows Startup folder.' }
$shortcutPath = [IO.Path]::GetFullPath((Join-Path $startupFolder 'CandleCast Research Autopilot.lnk'))
if ([IO.Path]::GetDirectoryName($shortcutPath) -ne [IO.Path]::GetFullPath($startupFolder).TrimEnd('\')) {
    throw 'Startup shortcut escaped its intended folder.'
}
$modelFolder = if ($env:CANDLECAST_MODELS_DIR) { $env:CANDLECAST_MODELS_DIR } else { Join-Path $projectRoot 'models' }
$automationFolder = Join-Path $modelFolder 'autopilot'
$markerPath = Join-Path $automationFolder 'startup.json'

if ($Action -eq 'Status') {
    [pscustomobject]@{ installed = (Test-Path -LiteralPath $shortcutPath); shortcut = $shortcutPath; project = $projectRoot } | ConvertTo-Json
    exit 0
}
New-Item -ItemType Directory -Path $automationFolder -Force | Out-Null
if ($Action -eq 'Install') {
    if (-not (Test-Path -LiteralPath $pythonWindowless)) { throw 'Project virtual environment pythonw.exe is missing.' }
    New-Item -ItemType Directory -Path $startupFolder -Force | Out-Null
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $pythonWindowless
    $shortcut.Arguments = '-m app.autopilot_service'
    $shortcut.WorkingDirectory = $projectRoot
    $shortcut.WindowStyle = 7
    $shortcut.Description = 'CandleCast continuous research, forward scoring and model selection'
    $shortcut.Save()
    # No visible console. The service lock makes repeated installation safe.
    Start-Process -FilePath $pythonWindowless -ArgumentList '-m', 'app.autopilot_service' -WorkingDirectory $projectRoot -WindowStyle Hidden
} else {
    if (Test-Path -LiteralPath $shortcutPath) { Remove-Item -LiteralPath $shortcutPath }
    # Does not terminate application processes; Pause in Research stops new work immediately.
}
[ordered]@{ installed = ($Action -eq 'Install'); shortcut = $shortcutPath; project = $projectRoot;
    at = [DateTime]::UtcNow.ToString('o'); scope = 'current_user_sign_in' } | ConvertTo-Json | Set-Content -LiteralPath $markerPath -Encoding UTF8
Get-Content -LiteralPath $markerPath
