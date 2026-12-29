; Inno Setup recipe for Stash-Setup.exe. Run it with build.ps1.
; Raise Version for each release. Never change AppId, which is how Windows recognises an update.
#define Version "1.0.1"
; These can be replaced on the command line, to test without touching the real app or data.
#ifndef Name
  #define Name "Stash"
  #define Id "6F0B7C52-3C0E-4B7E-9A53-2D1C8E5A94F1"
  #define DataDir "{localappdata}\ProjectIndex"
  #define AppFiles "dist\Stash\*"
  #define RemoveOldShortcuts
#endif

[Setup]
AppId={{{#Id}}
AppName={#Name}
AppVersion={#Version}
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\{#Name}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableProgramGroupPage=yes
DisableDirPage=auto
WizardStyle=modern
SetupIconFile=..\projindex\icon.ico
UninstallDisplayIcon={app}\Stash.exe
OutputDir=dist
OutputBaseFilename=Stash-Setup
Compression=lzma2
SolidCompression=yes
LZMANumBlockThreads=4

[Tasks]
Name: desktopicon; Description: "Add a desktop shortcut"

[InstallDelete]
; Libraries left from an older version could be loaded by mistake.
Type: filesandordirs; Name: "{app}\_internal"
; The app was called Project Index before it was renamed.
Type: files; Name: "{app}\Project Index.exe"
Type: files; Name: "{app}\Project Index MCP.exe"
#ifdef RemoveOldShortcuts
Type: files; Name: "{userprograms}\Project Index.lnk"
Type: files; Name: "{userdesktop}\Project Index.lnk"
#endif

[Files]
Source: "{#AppFiles}"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#Name}"; Filename: "{app}\Stash.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\{#Name}"; Filename: "{app}\Stash.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Stash.exe"; Description: "Open Stash"; Flags: nowait postinstall skipifsilent

[Code]
{ Updates and silent uninstalls always keep the user's data. }
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Data: String;
begin
  Data := ExpandConstant('{#DataDir}');
  if (Step <> usPostUninstall) or UninstallSilent or not DirExists(Data) then
    Exit;
  if MsgBox('Also delete your project list, notes and settings?' + #13#10#13#10 +
      'This includes summaries and run instructions, and cannot be undone. Your project folders are not ' +
      'deleted. Choose No to keep everything for if you install again.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
    Exit;
  if not DelTree(Data, True, True, True) then
    MsgBox('Some files could not be deleted, probably because they are in use. You can delete this folder ' +
      'yourself:' + #13#10#13#10 + Data, mbError, MB_OK);
end;
