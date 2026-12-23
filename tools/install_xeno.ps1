# XENO-Browser per-user installer (no admin): copy binary, shortcuts, default-app capabilities.
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\install_xeno.ps1 -ExePath dist\xeno-browser-windows-x64.exe
#   powershell -ExecutionPolicy Bypass -File tools\install_xeno.ps1 -Uninstall
param(
    [string]$ExePath = "",
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$AppName = "XENO-Browser"
$InstallDir = Join-Path $env:LOCALAPPDATA "XENO-Browser"
$TargetExe = Join-Path $InstallDir "xeno-browser-windows-x64.exe"
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$Desktop = [Environment]::GetFolderPath("Desktop")
$ShortcutName = "$AppName.lnk"
$ProgId = "XenoHTML"

function Remove-Shortcut([string]$path) {
    if (Test-Path $path) { Remove-Item $path -Force }
}

if ($Uninstall) {
    Remove-Shortcut (Join-Path $Desktop $ShortcutName)
    Remove-Shortcut (Join-Path $StartMenu $ShortcutName)
    foreach ($key in @(
        "HKCU:\Software\XENO-Browser",
        "HKCU:\Software\Classes\$ProgId"
    )) {
        if (Test-Path $key) { Remove-Item $key -Recurse -Force }
    }
    try {
        $ra = Get-ItemProperty "HKCU:\Software\RegisteredApplications" -ErrorAction Stop
        if ($null -ne $ra.$AppName) {
            Remove-ItemProperty "HKCU:\Software\RegisteredApplications" -Name $AppName -Force
        }
    } catch {}
    if (Test-Path $InstallDir) { Remove-Item $InstallDir -Recurse -Force }
    Write-Host "XENO uninstalled. Windows may still list it under Default apps until the next sign-in."
    exit 0
}

if (-not $ExePath -or -not (Test-Path $ExePath)) {
    $candidates = @(
        (Join-Path $PSScriptRoot "..\dist\xeno-browser-windows-x64.exe"),
        (Join-Path $PSScriptRoot "..\dist\xeno-browser-daily.exe")
    )
    $ExePath = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $ExePath -or -not (Test-Path $ExePath)) {
    throw "No XENO binary found. Pass -ExePath <file>."
}
$ExePath = (Resolve-Path $ExePath).Path

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Path $ExePath -Destination $TargetExe -Force

$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @($Desktop, $StartMenu)) {
    $lnk = $ws.CreateShortcut((Join-Path $dir $ShortcutName))
    $lnk.TargetPath = $TargetExe
    $lnk.WorkingDirectory = $InstallDir
    $lnk.Description = "XENO-Browser"
    $lnk.Save()
}

# Register per-user URL capabilities. Windows 10/11 protects UserChoice:
# the user must confirm in Settings > Default apps (we open it below).
New-Item -Path "HKCU:\Software\XENO-Browser\Capabilities" -Force | Out-Null
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities" ApplicationName $AppName
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities" ApplicationDescription "XENO-Browser - XL + XVM + WebView2"
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities" ApplicationIcon "$TargetExe,0"
New-Item -Path "HKCU:\Software\XENO-Browser\Capabilities\URLAssociations" -Force | Out-Null
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities\URLAssociations" http $ProgId
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities\URLAssociations" https $ProgId
New-Item -Path "HKCU:\Software\RegisteredApplications" -Force | Out-Null
Set-ItemProperty "HKCU:\Software\RegisteredApplications" $AppName "Software\XENO-Browser\Capabilities"

New-Item -Path "HKCU:\Software\Classes\$ProgId\shell\open\command" -Force | Out-Null
Set-Item -Path "HKCU:\Software\Classes\$ProgId\shell\open\command" -Value "`"$TargetExe`" `"%1`""
New-Item -Path "HKCU:\Software\Classes\$ProgId\DefaultIcon" -Force | Out-Null
Set-Item -Path "HKCU:\Software\Classes\$ProgId\DefaultIcon" -Value "$TargetExe,0"

Write-Host "Installed: $TargetExe"
Write-Host "Shortcuts: $Desktop\$ShortcutName, $StartMenu\$ShortcutName"
Write-Host "Opening Windows Default apps - choose XENO-Browser for http/https."
Start-Process "ms-settings:defaultapps"
