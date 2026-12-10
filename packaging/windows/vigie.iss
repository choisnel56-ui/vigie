; Programme d'installation de Vigie pour Windows 10/11 (Inno Setup 6)
#define AppVersion GetEnv("VIGIE_VERSION")
#if AppVersion == ""
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8E4E0949-B295-43BF-A709-5B87C461E07B}
AppName=Vigie
AppVersion={#AppVersion}
AppVerName=Vigie {#AppVersion}
AppPublisher=choisnel56-ui
AppComments=Navigateur web axé sur la vie privée
DefaultDirName={autopf}\Vigie
DefaultGroupName=Vigie
DisableProgramGroupPage=yes
; installation sans droits administrateur par défaut (choix possible)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=Vigie-Installation-{#AppVersion}
SetupIconFile=..\..\icones\vigie.ico
UninstallDisplayIcon={app}\Vigie.exe
UninstallDisplayName=Vigie — navigateur web
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\Vigie\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"
Source: "..\..\TIERS.md"; DestDir: "{app}"; DestName: "TIERS.txt"

[InstallDelete]
; une mise à jour remplace entièrement l'ancienne version
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\Vigie"; Filename: "{app}\Vigie.exe"; Comment: "Navigateur web axé sur la vie privée"; AppUserModelID: "choisnel56.Vigie"
Name: "{autodesktop}\Vigie"; Filename: "{app}\Vigie.exe"; Tasks: desktopicon; AppUserModelID: "choisnel56.Vigie"

[Run]
Filename: "{app}\Vigie.exe"; Description: "{cm:LaunchProgram,Vigie}"; Flags: nowait postinstall skipifsilent
; Mise à jour lancée depuis Vigie (installation silencieuse) : Vigie est rouvert à la fin.
Filename: "{app}\Vigie.exe"; Flags: nowait; Check: RelancerApres

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
// Vrai quand l'installation a été lancée par le bouton « Mise à jour » de Vigie.
function RelancerApres(): Boolean;
var i: Integer;
begin
  Result := False;
  for i := 1 to ParamCount do
    if CompareText(ParamStr(i), '/RELANCER') = 0 then Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  // En mode silencieux, aucune question : les réglages sont conservés.
  if (CurUninstallStep = usPostUninstall) and (not UninstallSilent()) and
     (DirExists(ExpandConstant('{localappdata}\Vigie')) or DirExists(ExpandConstant('{userappdata}\Vigie'))) then
    if MsgBox('Supprimer aussi les réglages et les données de Vigie (cookies, modèle de traduction, liste de blocage) ?',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      DelTree(ExpandConstant('{localappdata}\Vigie'), True, True, True);
      DelTree(ExpandConstant('{userappdata}\Vigie'), True, True, True);
    end;
end;
