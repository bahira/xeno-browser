# XENO-Browser per-user installer (no admin): copy binary, shortcuts, default-app capabilities.
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\install_xeno.ps1 -ExePath dist\xeno-browser-windows-x64.exe
#   powershell -ExecutionPolicy Bypass -File tools\install_xeno.ps1 -ExePath dist\xeno-browser-windows-x64.exe -NoOpenSettings
#   powershell -ExecutionPolicy Bypass -File tools\install_xeno.ps1 -Uninstall
#   powershell -ExecutionPolicy Bypass -File tools\install_xeno.ps1 -Uninstall -PurgeData
param(
    [string]$ExePath = "",
    [switch]$Uninstall,
    [switch]$PurgeData,
    [switch]$NoOpenSettings
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$AppName = "XENO-Browser"
$InstallDir = Join-Path $env:LOCALAPPDATA "XENO-Browser"
$AppDir = Join-Path $InstallDir "app"
$TargetExe = Join-Path $AppDir "xeno-browser-windows-x64.exe"
$LegacyExe = Join-Path $InstallDir "xeno-browser-windows-x64.exe"
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$Desktop = [Environment]::GetFolderPath("Desktop")
$ShortcutName = "$AppName.lnk"
$ProgId = "XenoHTML"

function Remove-Shortcut([string]$path) {
    if (Test-Path $path) { Remove-Item $path -Force }
}

function Assert-NotRunning {
    $running = @(Get-Process -Name "xeno-browser-windows-x64", "xeno-browser-daily" -ErrorAction SilentlyContinue)
    if ($running.Count -gt 0) {
        $pids = ($running | ForEach-Object { $_.Id }) -join ", "
        throw "XENO-Browser is currently running (PID: $pids). Please close it before continuing."
    }
}

if ($Uninstall) {
    Assert-NotRunning
    Remove-Shortcut (Join-Path $Desktop $ShortcutName)
    Remove-Shortcut (Join-Path $StartMenu $ShortcutName)
    foreach ($key in @(
        "HKCU:\Software\XENO-Browser",
        "HKCU:\Software\Classes\$ProgId"
    )) {
        if (Test-Path $key) { Remove-Item $key -Recurse -Force }
    }
    if (Test-Path "HKCU:\Software\RegisteredApplications") {
        $ra = Get-ItemProperty "HKCU:\Software\RegisteredApplications" -ErrorAction SilentlyContinue
        if ($null -ne $ra -and $null -ne $ra.PSObject.Properties[$AppName]) {
            Remove-ItemProperty "HKCU:\Software\RegisteredApplications" -Name $AppName -Force
        }
    }
    if (Test-Path $AppDir) { Remove-Item $AppDir -Recurse -Force }
    if (Test-Path $LegacyExe) { Remove-Item $LegacyExe -Force }
    if ($PurgeData) {
        if (Test-Path $InstallDir) { Remove-Item $InstallDir -Recurse -Force }
        Write-Host "XENO uninstalled and user profile data purged ($InstallDir)."
    } else {
        if ((Test-Path $InstallDir) -and (@(Get-ChildItem -Force $InstallDir).Count -eq 0)) {
            Remove-Item $InstallDir -Force
        }
        Write-Host "XENO binary and shortcuts removed. User profiles preserved at $InstallDir (pass -PurgeData to delete)."
    }
    Write-Host "Windows may still list it under Default apps until the next sign-in."
    exit 0
}

if ($PSBoundParameters.ContainsKey("ExePath")) {
    if (-not $ExePath -or -not (Test-Path -LiteralPath $ExePath -PathType Leaf)) {
        throw "Specified -ExePath does not exist: $ExePath"
    }
} else {
    $candidates = @(
        (Join-Path $PSScriptRoot "..\dist\xeno-browser-windows-x64.exe"),
        (Join-Path $PSScriptRoot "..\dist\xeno-browser-daily.exe")
    )
    $ExePath = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if (-not $ExePath) {
        throw "No XENO binary found. Pass -ExePath <file>."
    }
}
$ExePath = (Resolve-Path -LiteralPath $ExePath).Path
if ([IO.Path]::GetFullPath($ExePath) -ieq [IO.Path]::GetFullPath($TargetExe)) {
    throw "Source -ExePath and install target are the same file ($TargetExe). Pass a build output path outside $AppDir."
}

Assert-NotRunning
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
Copy-Item -LiteralPath $ExePath -Destination $TargetExe -Force

$ws = $null
try {
    $ws = New-Object -ComObject WScript.Shell
    foreach ($dir in @($Desktop, $StartMenu)) {
        $lnk = $ws.CreateShortcut((Join-Path $dir $ShortcutName))
        try {
            $lnk.TargetPath = $TargetExe
            $lnk.WorkingDirectory = $AppDir
            $lnk.Description = "XENO-Browser"
            $lnk.Save()
        } finally {
            [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($lnk)
        }
    }
} finally {
    if ($null -ne $ws) {
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($ws)
    }
}

# Register per-user URL capabilities. Windows 10/11 protects UserChoice:
# the user must confirm in Settings > Default apps.
New-Item -Path "HKCU:\Software\XENO-Browser\Capabilities" -Force | Out-Null
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities" ApplicationName $AppName
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities" ApplicationDescription "XENO-Browser - XL + XVM + WebView2"
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities" ApplicationIcon "`"$TargetExe`",0"
New-Item -Path "HKCU:\Software\XENO-Browser\Capabilities\URLAssociations" -Force | Out-Null
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities\URLAssociations" http $ProgId
Set-ItemProperty "HKCU:\Software\XENO-Browser\Capabilities\URLAssociations" https $ProgId
New-Item -Path "HKCU:\Software\RegisteredApplications" -Force | Out-Null
Set-ItemProperty "HKCU:\Software\RegisteredApplications" $AppName "Software\XENO-Browser\Capabilities"

New-Item -Path "HKCU:\Software\Classes\$ProgId\shell\open\command" -Force | Out-Null
Set-Item -Path "HKCU:\Software\Classes\$ProgId\shell\open\command" -Value "`"$TargetExe`" `"%1`""
New-Item -Path "HKCU:\Software\Classes\$ProgId\DefaultIcon" -Force | Out-Null
Set-Item -Path "HKCU:\Software\Classes\$ProgId\DefaultIcon" -Value "`"$TargetExe`",0"

Write-Host "Installed: $TargetExe"
Write-Host "Shortcuts: $Desktop\$ShortcutName, $StartMenu\$ShortcutName"
if (-not $NoOpenSettings) {
    Write-Host "Opening Windows Default apps - choose XENO-Browser for http/https."
    Start-Process "ms-settings:defaultapps"
}
