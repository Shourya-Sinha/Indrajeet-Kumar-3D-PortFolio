# Installs JARVIS on a clean Windows machine as the owner would, uses it, updates it and removes it again.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$clock = [Diagnostics.Stopwatch]::StartNew()
function Step([string]$text) { Write-Host ("[{0,4:n0} s] {1}" -f $clock.Elapsed.TotalSeconds, $text) }
function Hello { try { return Invoke-RestMethod http://127.0.0.1:8765/api/hello -TimeoutSec 5 } catch { return $null } }
$log = "$env:LOCALAPPDATA\Jarvis\logs\jarvis.log"
$jarvis = "$env:LOCALAPPDATA\Programs\JARVIS\bin\jarvis.cmd"

Step 'install'
powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Yes -SkipOllama -Extras browser
if ($LASTEXITCODE -ne 0) { throw 'install.ps1 failed' }
$version = & $jarvis --version
Step "installed: $version"

$link = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Programs'))\JARVIS.lnk")
$icon = ($link.IconLocation -split ',')[0]
if (-not (Test-Path $icon)) { throw "the icon is missing: $icon" }
# The entry itself, only without opening a browser window on this machine.
$process = Start-Process $link.TargetPath -ArgumentList "$($link.Arguments) --no-browser" -WorkingDirectory $link.WorkingDirectory -PassThru
Step "started $($link.TargetPath) $($link.Arguments), process $($process.Id)"
$hello = $null
while (-not $hello -and $clock.Elapsed.TotalSeconds -lt 600 -and -not $process.HasExited) { $hello = Hello; if (-not $hello) { Start-Sleep 1 } }
if ($hello.app -ne 'JARVIS') {
    Step "it did not start; ended: $($process.HasExited), exit code: $($process.ExitCode)"
    if (Test-Path $log) { Get-Content $log -Tail 40 } else { 'no log file' }
    # The same again with a console, which shows what goes wrong before the log exists.
    cmd /c "`"$jarvis`" start --no-browser 2>&1" | Select-Object -First 60
    throw 'it did not start from the Start menu entry'
}
Step 'it answers'
$page = Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8765/
if ($page.Content -notmatch 'JARVIS Control Center' -or $page.Content -notmatch '/assets/') { throw 'the control panel is not part of the installation' }

$answer = (& $jarvis ask what time is it) -join ' '
Step "what time is it -> $answer"
if ($answer -notmatch 'It is \d\d:\d\d') { throw 'it did not answer' }
$status = (& $jarvis ask what is my cpu usage) -join ' '
Step "what is my cpu usage -> $status"
$open = (& $jarvis ask open notepad) -join ' '
Step "open notepad -> $open"
if (-not (Get-Process notepad -ErrorAction SilentlyContinue)) { throw 'Notepad is not open' }

$null = & $jarvis link
if ($LASTEXITCODE -ne 0) { throw 'no pairing code' }
& $jarvis autostart on
if (-not (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run').JARVIS) { throw 'no autostart entry' }
& $jarvis autostart off
& $jarvis backup
if ($LASTEXITCODE -ne 0) { throw 'no backup' }
Step 'doctor'
& $jarvis doctor
$global:LASTEXITCODE = 0

Step 'update while it is running'
powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Yes -SkipOllama -Extras browser
if ($LASTEXITCODE -ne 0) { throw 'the update failed' }
if (Hello) { throw 'the old version is still running' }

Step 'uninstall'
powershell -NoProfile -ExecutionPolicy Bypass -File uninstall.ps1
if (Test-Path "$env:LOCALAPPDATA\Programs\JARVIS") { throw 'files were left behind' }
if (-not (Test-Path "$env:LOCALAPPDATA\Jarvis\jarvis.db")) { throw 'the data of the owner is gone' }
Step 'done: installed, started from the Start menu entry, answered, opened a program, updated, uninstalled, data kept'
