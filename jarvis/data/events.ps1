# Reads signs of trouble from Windows. It changes nothing. JARVIS runs it as a child process and reads the JSON.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$since = (Get-Date).AddHours(-[double]$env:JARVIS_HOURS)
$out = @{ unavailable = @{} }

function Read-Part([string]$name, [scriptblock]$what) {
    try { $out[$name] = & $what } catch { $out.unavailable[$name] = "$($_.Exception.Message)".Trim() }
}
function Read-Events([hashtable]$filter, [int]$max = 200) {
    try { Get-WinEvent -FilterHashtable $filter -MaxEvents $max }
    catch { if ("$($_.FullyQualifiedErrorId)" -like 'NoMatchingEventsFound*') { @() } else { throw } }
}
function Field($event, [string]$name) {
    $xml = [xml]$event.ToXml()
    ($xml.Event.EventData.Data | Where-Object { $_.Name -eq $name } | Select-Object -First 1).'#text'
}

Read-Part 'antivirus' {
    $s = Get-MpComputerStatus
    @{ enabled = [bool]$s.AntivirusEnabled; realtime = [bool]$s.RealTimeProtectionEnabled; signature_days = [int]$s.AntivirusSignatureAge; tamper = [bool]$s.IsTamperProtected; mode = "$($s.AMRunningMode)" }
}
Read-Part 'detections' {
    , @(Read-Events @{ LogName = 'Microsoft-Windows-Windows Defender/Operational'; Id = 1116, 1117, 1118, 1119; StartTime = $since } | ForEach-Object {
        @{ time = $_.TimeCreated.ToString('s'); id = $_.Id; threat = (Field $_ 'Threat Name'); path = (Field $_ 'Path'); action = (Field $_ 'Action Name') }
    })
}
Read-Part 'firewall' { , @(Get-NetFirewallProfile | ForEach-Object { @{ name = "$($_.Name)"; enabled = ("$($_.Enabled)" -eq 'True') } }) }
Read-Part 'failed_logons' {
    , @(Read-Events @{ LogName = 'Security'; Id = 4625; StartTime = $since } 1000 | ForEach-Object { @{ time = $_.TimeCreated.ToString('s'); user = (Field $_ 'TargetUserName'); from = (Field $_ 'IpAddress') } })
}
Read-Part 'logs_cleared' {
    , @(Read-Events @{ LogName = 'System'; Id = 104; StartTime = $since } | ForEach-Object { @{ time = $_.TimeCreated.ToString('s'); text = "$($_.Message)" } })
}
Read-Part 'services' {
    , @(Read-Events @{ LogName = 'System'; ProviderName = 'Service Control Manager'; Id = 7045; StartTime = $since } | ForEach-Object { @{ time = $_.TimeCreated.ToString('s'); name = (Field $_ 'ServiceName'); path = (Field $_ 'ImagePath'); account = (Field $_ 'AccountName') } })
}
Read-Part 'scripts' {
    , @(Read-Events @{ LogName = 'Microsoft-Windows-PowerShell/Operational'; Id = 4104; Level = 3; StartTime = $since } 60 | ForEach-Object { $t = "$(Field $_ 'ScriptBlockText')"; @{ time = $_.TimeCreated.ToString('s'); path = "$(Field $_ 'Path')"; text = $t.Substring(0, [Math]::Min(1200, $t.Length)) } })
}
Read-Part 'autostart' {
    $keys = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\RunOnce'
    $found = @(foreach ($key in $keys) {
        if (Test-Path $key) { $item = Get-Item $key; foreach ($name in $item.GetValueNames()) { @{ where = $key; name = $name; command = "$($item.GetValue($name))" } } }
    })
    foreach ($folder in [Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('CommonStartup')) {
        if ($folder -and (Test-Path $folder)) { $found += @(Get-ChildItem $folder -File | Where-Object { $_.Name -ne 'desktop.ini' } | ForEach-Object { @{ where = $folder; name = $_.Name; command = $_.FullName } }) }
    }
    , @($found)
}
Read-Part 'tasks' {
    , @(Get-ScheduledTask | Where-Object { $_.TaskPath -notlike '\Microsoft\*' -and $_.State -ne 'Disabled' } | Select-Object -First 200 | ForEach-Object {
        $t = $_; foreach ($a in $t.Actions) { if ($a.Execute) { @{ name = "$($t.TaskPath)$($t.TaskName)"; command = "$($a.Execute) $($a.Arguments)".Trim(); author = "$($t.Author)" } } }
    })
}
Read-Part 'updates' {
    $last = Get-HotFix | Where-Object { $_.InstalledOn } | Sort-Object InstalledOn | Select-Object -Last 1
    @{ last = $(if ($last) { $last.InstalledOn.ToString('yyyy-MM-dd') } else { '' }); id = "$($last.HotFixID)" }
}
$out | ConvertTo-Json -Depth 6 -Compress
