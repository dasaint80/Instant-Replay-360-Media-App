; Inno Setup script for Replay360. Build with build.bat (or ISCC.exe Replay360.iss).
#define AppVersion "1.0.0"

[Setup]
AppId={{6F3E2A0B-3600-4D55-9C1A-52A1C0FFEE36}
AppName=Replay360
AppVersion={#AppVersion}
AppPublisher=Replay360
DefaultDirName={autopf}\Replay360
DefaultGroupName=Replay360
DisableProgramGroupPage=yes
; installs without admin rights (just for the current user); can still choose all users
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=installer
OutputBaseFilename=Replay360-Setup-{#AppVersion}
SetupIconFile=replay360.ico
UninstallDisplayIcon={app}\Replay360.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\Replay360.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "ffmpeg\ffmpeg.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "ffmpeg\LICENSE"; DestDir: "{app}"; DestName: "FFmpeg-LICENSE.txt"; Flags: ignoreversion
Source: "README.txt"; DestDir: "{app}"; Flags: ignoreversion isreadme

[Icons]
Name: "{group}\Replay360"; Filename: "{app}\Replay360.exe"
Name: "{group}\Replay360 README"; Filename: "{app}\README.txt"
Name: "{group}\Uninstall Replay360"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Replay360"; Filename: "{app}\Replay360.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Replay360.exe"; Description: "Start Replay360"; Flags: nowait postinstall skipifsilent
