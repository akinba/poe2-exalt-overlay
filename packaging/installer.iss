; PoE2 Exalt Overlay - Inno Setup 6 Installer Script
; Per-user install (%LOCALAPPDATA%\Programs\PoE2 Exalt Overlay): no UAC prompt, preserves %APPDATA% user settings.

#ifndef MyAppVersion
  #define MyAppVersion "1.52.0"
#endif

#define MyAppName "PoE2 Exalt Overlay"
#define MyAppPublisher "PoE2 Exalt Overlay Contributors"
#define MyAppURL "https://github.com/akinba/poe2-exalt-overlay"
#define MyAppExeName "PoE2-Exalt-Overlay.exe"
#define SourceDir "..\dist\PoE2-Exalt-Overlay"

[Setup]
AppId={{8F4B9A2E-5C31-4E7D-B62A-9D14E3F07A19}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=PoE2-Exalt-Overlay-Setup
SetupIconFile=app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
CloseApplicationsFilter=PoE2-Exalt-Overlay.exe
RestartApplications=no
VersionInfoVersion={#MyAppVersion}.0
VersionInfoProductName={#MyAppName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Windows Setup
#ifdef SIGNTOOL_CMD
SignTool=default
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
#if FileExists(AddBackslash(CompilerPath) + "Languages\Turkish.isl")
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
#endif
#if FileExists(AddBackslash(CompilerPath) + "Languages\ChineseSimplified.isl")
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
; Normal interactive install: user chooses whether to launch
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent; Check: not ShouldRelaunch
; Auto-updater silent install (/SILENT /RELAUNCH=1 /PREVVER=x.y.z): always relaunches with What's New banner
Filename: "{app}\{#MyAppExeName}"; Parameters: "{code:GetRelaunchParams}"; Flags: nowait; Check: ShouldRelaunch

[Code]
function ShouldRelaunch: Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;

function GetRelaunchParams(Param: String): String;
var
  PrevVer: String;
begin
  PrevVer := ExpandConstant('{param:PREVVER|}');
  if PrevVer <> '' then
    Result := '--updated-from=' + PrevVer
  else
    Result := '';
end;
