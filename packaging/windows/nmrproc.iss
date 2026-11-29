; Inno Setup script for the Windows installer. Built by the release workflow:
;   iscc /DAppVersion=0.1.0b1 /DNumericVersion=0.1.0 packaging\windows\nmrproc.iss
; (run from the repository root, after PyInstaller has made dist\nmrproc).
;
; Installs for the current user only, so students do not need administrator rights.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef NumericVersion
  #define NumericVersion "0.0.0"
#endif
#define Root "..\.."

[Setup]
; AppId identifies the program for upgrades and uninstalling: never change it.
AppId={{8B6E2C4F-6D1A-4F3B-9C2E-5A7D1E0F4B21}
AppName=nmrproc
AppVersion={#AppVersion}
AppVerName=nmrproc {#AppVersion}
AppPublisher=nmrproc project
AppPublisherURL=https://github.com/a-vreugdenhil/nmr-processing
AppSupportURL=https://github.com/a-vreugdenhil/nmr-processing/issues
VersionInfoVersion={#NumericVersion}
DefaultDirName={autopf}\nmrproc
DefaultGroupName=nmrproc
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile={#Root}\LICENSE
SetupIconFile={#Root}\packaging\icons\nmrproc.ico
UninstallDisplayIcon={app}\nmrproc.exe
OutputDir={#Root}\dist\installers
OutputBaseFilename=nmrproc-{#AppVersion}-windows-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "association"; Description: "Open .nmrproc session files with nmrproc"; GroupDescription: "File types:"

[Files]
Source: "{#Root}\dist\nmrproc\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Remove the previous version's files so an upgrade does not leave stale libraries behind.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\nmrproc"; Filename: "{app}\nmrproc.exe"
Name: "{autodesktop}\nmrproc"; Filename: "{app}\nmrproc.exe"; Tasks: desktopicon

[Registry]
; HKA = the current user's registry when installed without administrator rights.
Root: HKA; Subkey: "Software\Classes\.nmrproc\OpenWithProgids"; ValueType: string; ValueName: "nmrproc.session"; ValueData: ""; Flags: uninsdeletevalue; Tasks: association
Root: HKA; Subkey: "Software\Classes\nmrproc.session"; ValueType: string; ValueName: ""; ValueData: "nmrproc session"; Flags: uninsdeletekey; Tasks: association
Root: HKA; Subkey: "Software\Classes\nmrproc.session\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\nmrproc.exe,0"; Tasks: association
Root: HKA; Subkey: "Software\Classes\nmrproc.session\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\nmrproc.exe"" ""%1"""; Tasks: association

[Run]
Filename: "{app}\nmrproc.exe"; Description: "{cm:LaunchProgram,nmrproc}"; Flags: nowait postinstall skipifsilent
