<#
.SYNOPSIS
  Removes JARVIS. Your data stays, unless you add -Data.
#>
param([switch]$Data, [switch]$Yes)
$ErrorActionPreference = 'Stop'
$target = Join-Path $env:LOCALAPPDATA 'Programs\JARVIS'
$home_ = Join-Path $env:LOCALAPPDATA 'Jarvis'
$command = Join-Path $target 'bin\jarvis.cmd'
if (Test-Path $command) {
    $ErrorActionPreference = 'Continue'
    & $command autostart off 2>&1 | Out-Null
    & $command stop 2>&1 | Out-Null
    $ErrorActionPreference = 'Stop'
}
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Programs')) 'JARVIS.lnk')
$bin = Join-Path $target 'bin'
$path = [Environment]::GetEnvironmentVariable('Path', 'User')
if ($path) { [Environment]::SetEnvironmentVariable('Path', (($path -split ';') | Where-Object { $_ -and $_ -ne $bin }) -join ';', 'User') }
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue 'HKCU:\Software\Classes\AppUserModelId\JARVIS.Assistant'
for ($i = 0; $i -lt 10 -and (Test-Path $target); $i++) { Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $target; if (Test-Path $target) { Start-Sleep 1 } }
if (Test-Path $target) { Write-Host "Some files in $target are still in use. Delete the folder after a restart." } else { Write-Host 'JARVIS was removed.' }
if ($Data -and (Test-Path $home_)) {
    if ($Yes -or (Read-Host "Delete memory, conversations, settings, logs and backups in $home_? Type DELETE to confirm") -ceq 'DELETE') {
        Remove-Item -Recurse -Force $home_
        Write-Host 'Your data was deleted. API keys in the Windows Credential Manager are listed there under jarvis-desktop.'
    }
} elseif (Test-Path $home_) { Write-Host "Your data is still in $home_. API keys are in the Windows Credential Manager under jarvis-desktop." }
