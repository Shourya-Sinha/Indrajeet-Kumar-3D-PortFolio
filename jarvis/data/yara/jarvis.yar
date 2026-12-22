/* JARVIS's own rules. They look for techniques, not for single malware families, so a match means
   "look closer". Put further rules into the folder yara-rules in the JARVIS data folder. */

rule Eicar_Test_File
{
    meta:
        title = "Antivirus test file"
        severity = "info"
        fix = "This harmless file only tests scanners. Delete it when you are done."
    strings:
        $a = "$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
    condition:
        $a in (0..200)
}

rule Hidden_PowerShell_Download
{
    meta:
        title = "Hidden PowerShell that downloads and runs code"
        severity = "high"
        fix = "Do not run it. Find out which program created the file, then delete it."
    strings:
        $ps = "powershell" nocase ascii wide
        $hide1 = /-w(indowstyle)?\s+hidden/ nocase ascii wide
        $hide2 = /-e(nc(odedcommand)?)?\s+[A-Za-z0-9+\/=]{60,}/ nocase ascii wide
        $hide3 = "bypass" nocase ascii wide
        $get1 = "DownloadString" nocase ascii wide
        $get2 = "DownloadFile" nocase ascii wide
        $get3 = "Invoke-WebRequest" nocase ascii wide
        $get4 = /\biex\b/ nocase ascii wide
        $get5 = "Invoke-Expression" nocase ascii wide
        $get6 = "FromBase64String" nocase ascii wide
    condition:
        filesize < 5MB and $ps and (($hide2) or (1 of ($hide1, $hide3) and 2 of ($get*)))
}

rule Office_Macro_Starts_Program
{
    meta:
        title = "Office macro that starts by itself and runs a program"
        severity = "high"
        fix = "Do not enable macros in this document. Ask the sender whether it is genuine."
    strings:
        $auto1 = "AutoOpen" nocase ascii wide
        $auto2 = "Document_Open" nocase ascii wide
        $auto3 = "Workbook_Open" nocase ascii wide
        $auto4 = "Auto_Open" nocase ascii wide
        $run1 = "WScript.Shell" nocase ascii wide
        $run2 = "Shell.Application" nocase ascii wide
        $run3 = "MSXML2.XMLHTTP" nocase ascii wide
        $run4 = "ADODB.Stream" nocase ascii wide
        $run5 = "powershell" nocase ascii wide
        $ole = { D0 CF 11 E0 A1 B1 1A E1 }
        $vba = "Attribute VB_Name" nocase ascii
    condition:
        ($ole at 0 or $vba) and 1 of ($auto*) and 1 of ($run*)
}

rule Web_Shell
{
    meta:
        title = "Web shell: a page that runs commands for whoever calls it"
        severity = "critical"
        fix = "Take the site offline, delete the file, and find out how it got there. Change all passwords of the server."
    strings:
        $php1 = /(eval|assert|system|passthru|shell_exec|popen|proc_open)\s*\(\s*(base64_decode|gzinflate|str_rot13|gzuncompress)?\s*\(?\s*\$_(GET|POST|REQUEST|COOKIE)/ nocase
        $php2 = /@?preg_replace\s*\(\s*['"]\/.*\/e['"]\s*,\s*\$_(GET|POST|REQUEST)/ nocase
        $jsp = /Runtime\.getRuntime\(\)\.exec\(\s*request\.getParameter/ nocase
        $aspx = /Process\.Start\([^)]*Request(\.|\[)/ nocase
        $asp = /(eval|execute)\s*\(?\s*request\s*\(/ nocase
    condition:
        filesize < 2MB and any of them
}

rule Browser_Password_Theft
{
    meta:
        title = "Program that reads saved browser passwords"
        severity = "high"
        fix = "Do not run it. If it already ran, change your passwords from another device."
    strings:
        $mz = { 4D 5A }
        $file1 = "\\Login Data" ascii wide nocase
        $file2 = "logins.json" ascii wide nocase
        $file3 = "key4.db" ascii wide nocase
        $crypt1 = "CryptUnprotectData" ascii wide
        $crypt2 = "os_crypt" ascii wide
        $send1 = "api.telegram.org/bot" ascii wide nocase
        $send2 = "discord.com/api/webhooks" ascii wide nocase
        $send3 = "discordapp.com/api/webhooks" ascii wide nocase
    condition:
        filesize < 60MB and ($mz at 0 or filesize < 1MB) and 1 of ($file*) and 1 of ($crypt*) and 1 of ($send*)
}

rule Script_Starts_Download
{
    meta:
        title = "Script that downloads and starts a program"
        severity = "medium"
        fix = "Open it in an editor and check which address it uses before running it."
    strings:
        $host1 = "WScript.Shell" nocase ascii wide
        $host2 = "CreateObject" nocase ascii wide
        $host3 = "ActiveXObject" nocase ascii wide
        $get1 = "XMLHTTP" nocase ascii wide
        $get2 = "bitsadmin" nocase ascii wide
        $get3 = /certutil(\.exe)?\s+[^\n]*-urlcache/ nocase ascii wide
        $get4 = /mshta(\.exe)?\s+["']?https?:/ nocase ascii wide
        $get5 = /regsvr32[^\n]{0,60}\/i:https?:/ nocase ascii wide
        $mz = { 4D 5A }
    condition:
        filesize < 3MB and not $mz at 0 and (any of ($get3, $get4, $get5) or (1 of ($host*) and 1 of ($get1, $get2) and (#host1 > 0 or #get2 > 0)))
}

rule Shortcut_Runs_Script
{
    meta:
        title = "Shortcut that starts a script instead of a program"
        severity = "high"
        fix = "Do not open it. Shortcuts from mails or downloads are a common way to start malware."
    strings:
        $lnk = { 4C 00 00 00 01 14 02 00 }
        $a = "powershell" nocase ascii wide
        $b = "mshta" nocase ascii wide
        $c = "cmd.exe" nocase ascii wide
        $d = "http" nocase ascii wide
        $e = "hidden" nocase ascii wide
    condition:
        $lnk at 0 and 1 of ($a, $b, $c) and 1 of ($d, $e)
}
