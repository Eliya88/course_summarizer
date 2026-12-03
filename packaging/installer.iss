; Inno Setup script: turns the PyInstaller folder into CourseSummarizer-Setup-<version>.exe.
; Installs for the current user only (no admin prompt) into %LOCALAPPDATA%\Programs\Course Summarizer.
; Settings, caches and logs live in %LOCALAPPDATA%\Course Summarizer and the API key in Windows Credential
; Manager; uninstalling leaves both, so a reinstall picks up where it left off.
; Build with packaging/build.ps1, which passes the version: iscc /DAppVersion=1.0.0 packaging\installer.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Course Summarizer"
#define AppExe "Course Summarizer.exe"

[Setup]
AppId={{6F1C2A4E-8B3D-4E57-9A61-2C5D7E9B0F13}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
AppPublisherURL=https://github.com/Eliya88/course_summarizer
AppSupportURL=https://github.com/Eliya88/course_summarizer/issues
AppUpdatesURL=https://github.com/Eliya88/course_summarizer/releases
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=CourseSummarizer-Setup-{#AppVersion}
SetupIconFile=..\assets\icon\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
; The in-app updater runs this silently and the [Run] entry below reopens the app, so Restart
; Manager mustn't reopen it a second time.
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; replace the whole program folder on upgrade, so files a new version dropped don't linger
Source: "..\build\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "CourseSummarizer.App"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon; AppUserModelID: "CourseSummarizer.App"

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; Settings > Install update runs the installer with /SILENT: open the new version when it's done.
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent
