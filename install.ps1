<#
.SYNOPSIS
  Installs JARVIS for the current Windows user, or updates it. No administrator rights are needed for JARVIS itself.
.DESCRIPTION
  1. finds or installs Python and Node.js (with winget, after asking)
  2. builds the control panel
  3. installs JARVIS into its own folder under %LOCALAPPDATA%\Programs\JARVIS
  4. adds the command "jarvis" and a Start menu entry
  Your data lives in %LOCALAPPDATA%\Jarvis and is never touched by an update.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install.ps1 -Extras voice,browser,security,piper
#>
param(
    [string[]]$Extras = @('voice', 'browser', 'security'),
    [switch]$Yes,          # do not ask, take the suggested answer
    [switch]$NoShortcut,
    [switch]$SkipOllama
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = Join-Path $env:LOCALAPPDATA 'Programs\JARVIS'
$known = 'voice', 'browser', 'security', 'piper', 'camera'
$Extras = @($Extras | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
foreach ($e in $Extras) { if ($known -notcontains $e) { throw "There is no extra '$e'. Choose from: $($known -join ', ')" } }

function Say([string]$text) { Write-Host "  $text" }
function Head([string]$text) { Write-Host ''; Write-Host $text -ForegroundColor Cyan }
function Ask([string]$question) { if ($Yes) { return $true }; return (Read-Host "  $question [Y/n]") -notmatch '^\s*[nN]' }
function Run([string]$what, [string]$program, [string[]]$arguments, [string]$folder = $here) {
    Push-Location $folder
    try {
        # Programs write progress to the error stream; only the exit code tells whether they failed.
        $before = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        & $program @arguments 2>&1 | ForEach-Object { "$_" } | Select-Object -Last 400 | Tee-Object -Variable output | Out-Null
        $ErrorActionPreference = $before
        if ($LASTEXITCODE -ne 0) { $output | Select-Object -Last 25 | ForEach-Object { Say $_ }; throw "$what did not work (exit code $LASTEXITCODE)." }
    } finally { Pop-Location }
}
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User') }
function Get-WithWinget([string]$id, [string]$name) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw "$name is needed, and winget is not available to install it. Install $name yourself, then run this again." }
    if (-not (Ask "$name is needed. Install it now with winget?")) { throw "$name is needed. Install it, then run this again." }
    winget install --id $id -e --source winget --accept-package-agreements --accept-source-agreements | Out-Host
    Refresh-Path
}
function Find-Python {
    # 3.11 to 3.13 have ready-made packages for everything JARVIS can use.
    foreach ($v in '3.12', '3.13', '3.11') {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $path = & { $ErrorActionPreference = 'Continue'; py "-$v" -c 'import sys; print(sys.executable)' 2>$null }
            if ($LASTEXITCODE -eq 0 -and $path) { return "$path".Trim() }
        }
    }
    foreach ($name in 'python', 'python3') {
        $found = Get-Command $name -ErrorAction SilentlyContinue
        if ($found -and $found.Source -notlike '*WindowsApps*') {
            $version = & $found.Source -c 'import sys; print(sys.version_info[0]*100+sys.version_info[1])'
            if ([int]$version -ge 311 -and [int]$version -le 313) { return $found.Source }
        }
    }
    return $null
}
function Test-Node {
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) { return $false }
    $v = [version]((node --version).TrimStart('v'))
    return ($v.Major -eq 20 -and $v.Minor -ge 19) -or ($v.Major -eq 22 -and $v.Minor -ge 12) -or $v.Major -ge 24
}

Write-Host 'JARVIS setup' -ForegroundColor White

Head '1. Python and Node.js'
$python = Find-Python
if (-not $python) { Get-WithWinget 'Python.Python.3.12' 'Python 3.12'; $python = Find-Python }
if (-not $python) { throw 'Python was installed but is not found yet. Open a new PowerShell window and run this again.' }
Say "Python: $python"
if (-not (Test-Node)) { Get-WithWinget 'OpenJS.NodeJS.LTS' 'Node.js (to build the control panel)' }
if (-not (Test-Node)) { throw 'Node.js was installed but is not found yet. Open a new PowerShell window and run this again.' }
Say "Node.js: $(node --version)"

Head '2. Control panel'
Say 'Building it. This takes about a minute the first time.'
$npm = (Get-Command npm.cmd).Source
Run 'Fetching the parts of the control panel' $npm @('ci', '--no-audit', '--no-fund') (Join-Path $here 'ui')
Run 'Building the control panel' $npm @('run', 'build') (Join-Path $here 'ui')

Head '3. JARVIS'
$venv = Join-Path $target 'venv'
$exe = Join-Path $venv 'Scripts\python.exe'
if (Test-Path (Join-Path $target 'bin\jarvis.cmd')) {
    Say 'Stopping the running JARVIS, if there is one.'
    & { $ErrorActionPreference = 'Continue'; & (Join-Path $target 'bin\jarvis.cmd') stop 2>&1 | Out-Null }
}
New-Item -ItemType Directory -Force $target | Out-Null
if (-not (Test-Path $exe)) { Run 'Creating the program folder' $python @('-m', 'venv', $venv) }
$what = if ($Extras.Count) { "$here[$($Extras -join ',')]" } else { $here }
Say "Installing with: $(if ($Extras.Count) { $Extras -join ', ' } else { 'no extras' }). The first time this downloads several hundred MB."
Run 'Updating the installer' $exe @('-m', 'pip', 'install', '--quiet', '--upgrade', 'pip')
Run 'Installing JARVIS' $exe @('-m', 'pip', 'install', '--quiet', '--upgrade', $what)
Run 'Installing JARVIS' $exe @('-m', 'pip', 'install', '--quiet', '--force-reinstall', '--no-deps', $here)

Head '4. Command and Start menu'
$bin = Join-Path $target 'bin'
New-Item -ItemType Directory -Force $bin | Out-Null
# -P: the installed program counts, also when the terminal is in a folder that contains something called jarvis.
Set-Content -Encoding ascii (Join-Path $bin 'jarvis.cmd') "@echo off`r`n`"%~dp0..\venv\Scripts\python.exe`" -P -m jarvis %*"
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (($userPath -split ';') -notcontains $bin) { [Environment]::SetEnvironmentVariable('Path', (@($userPath.TrimEnd(';'), $bin) | Where-Object { $_ }) -join ';', 'User') }
$env:Path = "$env:Path;$bin"
Say 'The command "jarvis" works in every new terminal.'
if (-not $NoShortcut) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) 'JARVIS.lnk'))
    $link.TargetPath = Join-Path $venv 'Scripts\pythonw.exe'
    $link.Arguments = '-P -m jarvis start'
    $link.WorkingDirectory = $env:USERPROFILE
    $link.IconLocation = (Join-Path $venv 'Lib\site-packages\jarvis\data\jarvis.ico')
    $link.Description = 'JARVIS, your assistant on this computer'
    $link.Save()
    Say 'JARVIS is in the Start menu.'
}

if (-not $SkipOllama) {
    Head '5. A model on this computer'
    $model = & $exe -c "from jarvis.config.settings import initial_settings as s; print(next((m['model'] for m in s()['models'] if m['provider'] == 'ollama'), ''))"
    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
        if (Ask 'Ollama runs AI models on your computer, free and private. Install it with winget?') { try { winget install --id Ollama.Ollama -e --source winget --accept-package-agreements --accept-source-agreements | Out-Host; Refresh-Path } catch { Say "Ollama was not installed: $_" } }
    } else { Say 'Ollama is installed.' }
    if ($model -and (Get-Command ollama -ErrorAction SilentlyContinue) -and (Ask "Download the model $model now? It has about 3.4 GB.")) { & { $ErrorActionPreference = 'Continue'; ollama pull $model } }
    Say 'You can also do both later on the page AI Models.'
}

Head 'Done'
Say 'Start JARVIS from the Start menu, or type: jarvis start'
Say 'What works and what is missing: jarvis doctor'
