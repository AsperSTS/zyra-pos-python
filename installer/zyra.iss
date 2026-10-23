; Instalador de Zyra para Windows — Inno Setup 6
;
; Se compila con:  iscc installer\zyra.iss
; Espera que build\build_windows.py ya haya dejado la salida en dist\Zyra\.
;
; Inno Setup y no MSI/WiX porque: es gratis, produce un solo .exe que el
; cliente hace doble clic, trae traducción al español lista, y maneja bien el
; caso de "instalar sobre una versión anterior sin perder la base de datos".

#define AppName        "Zyra"
#define AppVersion     "2.1.0"
#define AppPublisher   "Zyra POS"
#define AppExeName     "Zyra.exe"
#define AppId          "{{8F3C1A64-2E7B-4D19-9A55-7C0E4B21D8A3}"

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoVersion={#AppVersion}

; Se instala por usuario: no pide contraseña de administrador, que en una
; tiendita normalmente nadie sabe. Cambiar a "admin" sólo si de verdad hace
; falta instalar para todos los usuarios de la PC.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes

OutputDir=..\dist\installer
OutputBaseFilename=Zyra-{#AppVersion}-setup
UninstallDisplayIcon={app}\{#AppExeName}
WizardStyle=modern

; El ícono es opcional: sin este #if, Inno Setup aborta la compilación si el
; archivo no existe.
#if FileExists(AddBackslash(SourcePath) + "..\assets\icon.ico")
  SetupIconFile=..\assets\icon.ico
#endif

Compression=lzma2/max
SolidCompression=yes

; PySide6 sólo tiene builds de 64 bits.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

LicenseFile=..\LICENSE.txt
InfoBeforeFile=

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
spanish.CreateDesktopIcon=Crear un acceso directo en el &escritorio
spanish.LaunchApp=Abrir {#AppName} ahora
spanish.DataKept=Tus datos (productos, ventas, fiados) NO se borran al desinstalar.
english.CreateDesktopIcon=Create a &desktop shortcut
english.LaunchApp=Launch {#AppName} now
english.DataKept=Your data is NOT removed on uninstall.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; \
    GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce
Name: "startupicon"; Description: "Iniciar {#AppName} al encender la computadora"; \
    GroupDescription: "Opciones"; Flags: unchecked

[Files]
; Salida standalone de Nuitka: el .exe y todas sus DLLs.
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon
Name: "{userstartup}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: startupicon
; Revisa que todo funcione en ESTA computadora (vender, devolver, respaldar, importar, ventanas) sin tocar los datos del
; negocio, y avisa el resultado en pantalla. Útil en la primera sesión por AnyDesk.
Name: "{group}\{#AppName} — Autoprueba"; Filename: "{app}\{#AppExeName}"; Parameters: "--autoprueba --autoprueba-aviso"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchApp}"; \
    Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Sólo lo que genera la app dentro de su carpeta de instalación.
; La base de datos vive en %APPDATA%\Zyra y NO se toca: desinstalar para
; reinstalar una versión nueva no debe perder las ventas del negocio.
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]

// Si la app está abierta, los archivos están bloqueados y la instalación
// falla a la mitad. Mejor avisar antes de empezar.
function IsAppRunning(): Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  if Exec('cmd.exe',
          '/C tasklist /FI "IMAGENAME eq {#AppExeName}" | find /I "{#AppExeName}"',
          '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    Result := (ResultCode = 0);
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  if IsAppRunning() then
  begin
    if MsgBox('{#AppName} está abierto. Ciérralo antes de continuar.' + #13#10 +
              '¿Reintentar?', mbConfirmation, MB_RETRYCANCEL) = IDRETRY then
      Result := not IsAppRunning()
    else
      Result := False;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    MsgBox(ExpandConstant('{cm:DataKept}') + #13#10 + #13#10 +
           ExpandConstant('{userappdata}\{#AppName}'),
           mbInformation, MB_OK);
end;
