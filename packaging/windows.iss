; Install only application files. Never run the app or change user data on upgrade.
[Setup]
AppId=io.github.jamieli1201.photoatlas
AppName=Photo Atlas
AppVersion={#Version}
AppPublisher=Jamie Li
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\Photo Atlas
DisableDirPage=yes
DisableProgramGroupPage=yes
UsePreviousAppDir=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
WizardStyle=modern
SetupIconFile=..\src\photo_atlas\static\atlas.ico
UninstallDisplayIcon={app}\v{#Version}\Photo Atlas.exe
OutputDir=..\dist
OutputBaseFilename=Photo-Atlas-v{#Version}-Windows-x64
Compression=lzma2/fast
SolidCompression=yes
RestartApplications=no
CloseApplications=yes

[Files]
Source: "..\build\desktop\Photo Atlas\*"; DestDir: "{app}\v{#Version}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\WebView2.exe"; Flags: dontcopy

[Icons]
Name: "{userprograms}\Photo Atlas"; Filename: "{app}\v{#Version}\Photo Atlas.exe"; WorkingDir: "{app}\v{#Version}"; AppUserModelID: "JamieLi.PhotoAtlas"
Name: "{userdesktop}\Photo Atlas"; Filename: "{app}\v{#Version}\Photo Atlas.exe"; WorkingDir: "{app}\v{#Version}"; AppUserModelID: "JamieLi.PhotoAtlas"

[Code]
function HasWebView(): Boolean;
var
  Version: String;
  Key: String;
begin
  Key := 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := (RegQueryStringValue(HKCU, Key, 'pv', Version) or
             RegQueryStringValue(HKLM32, Key, 'pv', Version)) and
            (Version <> '') and (Version <> '0.0.0.0');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Status: Integer;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\atlas.sqlite3')) or
     FileExists(ExpandConstant('{app}\v{#Version}\atlas.sqlite3')) then
  begin
    Result := 'Photo Atlas found a private library in the installation folder. Choose a separate location.';
    exit;
  end;
  if not HasWebView() then
  begin
    ExtractTemporaryFile('WebView2.exe');
    if not Exec(ExpandConstant('{tmp}\WebView2.exe'), '/silent /install', '', SW_HIDE,
       ewWaitUntilTerminated, Status) or not HasWebView() then
      Result := 'Microsoft WebView2 could not be installed. Restart Windows and try again.';
  end;
end;
