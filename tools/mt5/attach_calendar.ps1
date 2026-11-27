# Attaches the read-only CandleCast calendar collector (MQL5\Experts\CandleCast\CandleCastLiveCalendar) to the first
# EURUSD chart of MetaTrader 5's current profile, so the terminal loads it on every start from then on.
#
# MT5 reads chart files only when it starts and rewrites them when it exits, so the terminal is closed while the chart
# file is edited. CandleCast's MT5 workers relaunch the terminal the moment it closes, so they are paused (suspended,
# not stopped) for those few seconds and resumed afterwards. The collector places no orders and uses no DLL or network.
#
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File tools\mt5\attach_calendar.ps1
param([int]$WaitSeconds = 90)
$ErrorActionPreference = 'Stop'

$data = Get-ChildItem "$env:APPDATA\MetaQuotes\Terminal" -Directory |
    Where-Object { Test-Path "$($_.FullName)\MQL5\Experts\CandleCast\CandleCastLiveCalendar.ex5" } | Select-Object -First 1
if (-not $data) { throw 'CandleCastLiveCalendar.ex5 is not in any MT5 data folder (MQL5\Experts\CandleCast).' }
$data = $data.FullName
$profileName = ((Get-Content "$data\config\common.ini") -match '^ProfileLast=' | Select-Object -First 1) -replace '^ProfileLast=', ''
if (-not $profileName) { $profileName = 'Default' }
$charts = Get-ChildItem "$data\MQL5\Profiles\Charts\$profileName" -Filter *.chr | Sort-Object Name
if (-not $charts) { throw "Profile '$profileName' has no charts. Open one EURUSD chart in MT5 first." }

function Read-Chart($path) {
    $text = [IO.File]::ReadAllText($path, [Text.Encoding]::Unicode)
    return $text.TrimStart([char]0xFEFF)
}
if ($charts | Where-Object { (Read-Chart $_.FullName) -match 'CandleCastLiveCalendar' }) {
    Write-Host "Already attached in profile '$profileName'."
    exit 0
}
$target = $charts | Where-Object { (Read-Chart $_.FullName) -match '(?m)^symbol=EURUSD\s*$' } | Select-Object -First 1
if (-not $target) { $target = $charts[0] }

$block = "<expert>`r`nname=CandleCastLiveCalendar`r`npath=Experts\CandleCast\CandleCastLiveCalendar.ex5`r`nexpertmode=0`r`n" +
         "<inputs>`r`nOutputFile=candlecast_calendar_live.csv`r`n</inputs>`r`n</expert>`r`n"

if (-not ('CandleCast.Nt' -as [type])) {
    Add-Type -Namespace CandleCast -Name Nt -MemberDefinition @'
[DllImport("ntdll.dll")] public static extern int NtSuspendProcess(IntPtr h);
[DllImport("ntdll.dll")] public static extern int NtResumeProcess(IntPtr h);
'@
}
$terminal = Get-Process terminal64 -ErrorAction SilentlyContinue
$exe = if ($terminal) { $terminal[0].Path } else { 'C:\Program Files\MetaTrader 5\terminal64.exe' }
$workers = Get-CimInstance Win32_Process |
    Where-Object { $_.Name -in 'python.exe', 'pythonw.exe' -and $_.CommandLine -match 'app\.|multiprocessing' } |
    ForEach-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
$loaded = $false
try {
    foreach ($p in $workers) { [void][CandleCast.Nt]::NtSuspendProcess($p.Handle) }
    foreach ($t in $terminal) { [void]$t.CloseMainWindow() }
    foreach ($t in $terminal) { if (-not $t.WaitForExit(30000)) { throw 'MetaTrader 5 did not close within 30 seconds.' } }
    $text = Read-Chart $target.FullName
    $at = $text.IndexOf("<window>")
    if ($at -lt 0) { throw "No <window> section in $($target.Name)." }
    Copy-Item $target.FullName "$($target.FullName).before-calendar" -Force
    [IO.File]::WriteAllText($target.FullName, $text.Insert($at, $block), (New-Object Text.UnicodeEncoding($false, $true)))
    $pattern = 'expert CandleCastLiveCalendar .*loaded successfully'
    $count = {
        $log = Get-ChildItem "$data\logs" -Filter *.log | Sort-Object LastWriteTime | Select-Object -Last 1
        @((Get-Content $log.FullName -Encoding Unicode) -match $pattern).Count
    }
    $before = & $count
    Start-Process -FilePath $exe
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while (-not $loaded -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 2
        $loaded = (& $count) -gt $before
    }
} finally {
    foreach ($p in $workers) { [void][CandleCast.Nt]::NtResumeProcess($p.Handle) }
}
if (-not $loaded) { throw "MT5 started but the collector did not report loading within $WaitSeconds seconds. Check $data\logs." }
Write-Host "Calendar collector attached to $($target.Name) in profile '$profileName'; MT5 loads it on every start."
