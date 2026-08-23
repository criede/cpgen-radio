; Inno Setup script - builds a Windows installer (dist\cpgen-setup.exe) from the
; PyInstaller onedir output at dist\cpgen\ (see build_portable.py, which must be run first).
; Run from the repository root with Inno Setup's own compiler:
;   iscc packaging\windows\installer.iss
;
; AppVersion is read from the CPGEN_VERSION environment variable (set from CI_COMMIT_TAG
; by .gitlab-ci.yml) if present, falling back to "dev" for a local test build.

#define MyAppVersion GetEnv("CPGEN_VERSION")
#if MyAppVersion == ""
  #define MyAppVersion "dev"
#endif

[Setup]
; Fixed AppId (a random, never-reused GUID) so Windows/Inno Setup recognize a later version
; as an upgrade of the same application rather than a separate install.
AppId={{4B7B6C7B-9D6E-4C0F-8B9C-6B0B7B6C7B6C}}
AppName=cpgen
AppVersion={#MyAppVersion}
AppPublisher=cpgen
DefaultDirName={autopf}\cpgen
DefaultGroupName=cpgen
DisableProgramGroupPage=yes
OutputDir=..\..\dist
OutputBaseFilename=cpgen-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\cpgen.exe
; Portable installs don't need admin rights bundled elsewhere, but writing to
; {autopf} (Program Files) does - "lowest" lets Inno Setup ask for elevation only if the
; chosen install directory actually needs it (e.g. a per-user directory wouldn't).
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; The whole PyInstaller onedir output (cpgen.exe plus every DLL/Qt resource it needs) -
; built by build_portable.py before this script runs, never checked into the repo itself.
Source: "..\..\dist\cpgen\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\cpgen"; Filename: "{app}\cpgen.exe"
Name: "{group}\{cm:UninstallProgram,cpgen}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\cpgen"; Filename: "{app}\cpgen.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\cpgen.exe"; Description: "{cm:LaunchProgram,cpgen}"; Flags: nowait postinstall skipifsilent
