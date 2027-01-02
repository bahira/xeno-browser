; XENO-Browser Inno Setup 6 Installer Script (per-user, --onedir zero-unpack)
; Build:
;   $env:XENO_BUNDLE_MODE="onedir"; pyinstaller xeno-browser.spec
;   iscc tools\xeno_installer.iss

#define MyAppName "XENO-Browser"
#define MyAppVersion "11.0.0"
#define MyAppPublisher "XENO Ecosystem"
#define MyAppURL "https://github.com/bahira/xeno-browser"
#define MyAppExeName "xeno-browser-windows-x64.exe"
#define MyDistDir "..\dist\xeno-browser-windows-x64"

[Setup]
AppId={{8E5F2A71-4C3B-4A9E-9F12-58454E4F6800}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=xeno-browser-setup-windows-x64
SetupIconFile=..\assets\xeno_browser.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut"; GroupDescription: "Additional shortcuts:"
Name: "defaultbrowser"; Description: "Register XENO-Browser as an available HTTP/HTTPS browser"; GroupDescription: "System integration:"

[Files]
Source: "{#MyDistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{#MyAppName} (Ultra-Light Rust Shell)"; Filename: "{app}\xeno-shell.exe"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Per-user Windows Default Browser capabilities (user confirms in Settings -> Default apps).
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\XENO-Browser"; ValueType: string; ValueData: "{#MyAppName}"; Flags: uninsdeletekey; Tasks: defaultbrowser
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\XENO-Browser\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#MyAppName}"; Tasks: defaultbrowser
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\XENO-Browser\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Hyper-Accelerated Hybrid Desktop Browser (C99 XL + XVM + WebView2)"; Tasks: defaultbrowser
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\XENO-Browser\Capabilities\URLAssociations"; ValueType: string; ValueName: "http"; ValueData: "XENO-BrowserURL"; Tasks: defaultbrowser
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\XENO-Browser\Capabilities\URLAssociations"; ValueType: string; ValueName: "https"; ValueData: "XENO-BrowserURL"; Tasks: defaultbrowser
Root: HKCU; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "XENO-Browser"; ValueData: "Software\Clients\StartMenuInternet\XENO-Browser\Capabilities"; Flags: uninsdeletevalue; Tasks: defaultbrowser
Root: HKCU; Subkey: "Software\Classes\XENO-BrowserURL"; ValueType: string; ValueData: "XENO-Browser URL"; Flags: uninsdeletekey; Tasks: defaultbrowser
Root: HKCU; Subkey: "Software\Classes\XENO-BrowserURL\shell\open\command"; ValueType: string; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: defaultbrowser

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  // Preserve user profiles under %LOCALAPPDATA%\XENO-Browser unless /PURGEDATA is passed.
  if (CurUninstallStep = usPostUninstall) and (ExpandConstant('{param:PURGEDATA|0}') = '1') then
  begin
    DelTree(ExpandConstant('{localappdata}\XENO-Browser'), True, True, True);
  end;
end;
