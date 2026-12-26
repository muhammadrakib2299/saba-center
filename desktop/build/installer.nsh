; Saba Center's own part of the installer. electron-builder reads build/installer.nsh by itself
; (nsis.include) and puts it ahead of its own script, so what is defined here is used there.
;
; Installing over a copy that is open (D238; install review, installer A7). electron-builder's
; own check said only that the app "is running", and closed it with Stop-Process, which ends a
; process outright: the app's server never heard it, and nothing wrote that the stop was asked
; for. The next start counted whatever was running, an import or a clear, as having crashed,
; and on its last try filed it dead. This check says what closing the app does, closes it the
; way electron-builder does, and then writes the mark the app's own Exit writes
; (desktop/stop.cjs, worker.STOP_ASKED_FILE). After the close, not before: a copy that could
; not be closed and is left open must leave no mark, which would forgive the next real crash.
; And only when the app's server was still running as the installer came to close it, as the
; window writes it only then: a server that died by itself is a crash, and must count.
;
; Defining customCheckAppRunning takes electron-builder's check out of its
; allowOnlyOneInstallerInstance.nsh, with the two lines it needs, which are here instead. The
; close below is its own loop, unchanged.
;
; ASCII only: NSIS reads this file in the build machine's code page. And English only, as the
; app is: the installer is built in that one language (multiLanguageInstaller false in
; package.json, D241), so that electron-builder's lines around these boxes do not follow
; Windows' language while these stay English.

!include "LogicLib.nsh"
!include "getProcessInfo.nsh"
Var pid
Var sabaCenterServerRan

; Cancel quits before anything is put in or taken out: electron-builder checks for an open copy
; first, in its install section and at the start of its uninstall section.
!ifdef BUILD_UNINSTALLER
  !define SABA_CENTER_IS_OPEN "${PRODUCT_NAME} is open. Uninstalling closes it.$\n$\nBackground work stops.$\n$\nClick OK to close it and uninstall, or Cancel to leave it open and uninstall nothing."
  !define SABA_CENTER_CLOSED_BY "closed by the uninstaller"
!else
  !define SABA_CENTER_IS_OPEN "${PRODUCT_NAME} is open. Installing closes it.$\n$\nBackground work stops. An import or a clear carries on when ${PRODUCT_NAME} next opens; a selling run is not started again by itself.$\n$\nClick OK to close it and install, or Cancel to leave it open and install nothing."
  !define SABA_CENTER_CLOSED_BY "closed by the installer"
!endif

; Whether the app's server is running, where the window starts it: the program's
; resources\backend (desktop/main.cjs). Looked for before anything is closed, since afterwards
; nothing is running either way. 0 when it is, as electron-builder's FIND_PROCESS says it, with
; the same two ways of looking: PowerShell where it may run, and otherwise tasklist, for this
; Windows user's processes. tasklist knows the program's name and not its folder, so there another
; copy's server of this user counts as this one's, and the mark is written once too often: an
; attempt is given back that was not owed, and nothing is lost.
!macro sabaCenterServerIsRunning _RETURN
  ${if} $IsPowerShellAvailable == 0
    nsExec::Exec `"$PowerShellPath" -C "if ((Get-CimInstance -ClassName Win32_Process | ? {$$_.Path -and $$_.Path -ieq '$INSTDIR\resources\backend\tgsell-backend.exe'}).Count -gt 0) { exit 0 } else { exit 1 }"`
    Pop ${_RETURN}
  ${else}
    nsExec::Exec `"$CmdPath" /C tasklist /FI "USERNAME eq %USERNAME%" /FI "IMAGENAME eq tgsell-backend.exe" /FO CSV /NH | "$SYSDIR\findstr.exe" /B /I /C:"\"tgsell-backend.exe\""`
    Pop ${_RETURN}
  ${endIf}
!macroend

; The mark, in the app's data folder: %LOCALAPPDATA%\Saba Center\data, as desktop/main.cjs
; makes it (D116; desktop/datafolder.cjs). Only into a folder that is there: none is no app that
; ever ran, and nothing to give an attempt back to. What it says is never read; that it is there
; is the whole of it.
;
; And under the name the folder had until 0.2.4, TG Sell Automations: the copy this installer
; closes may be an older one, whose data is still there. The copy it installs moves that folder
; when it first starts, the mark with it, and its server reads the mark where it then is.
!macro sabaCenterStopMarkIn _FOLDER
  ${If} ${FileExists} "$R2\${_FOLDER}\data\*.*"
    ClearErrors
    FileOpen $R3 "$R2\${_FOLDER}\data\worker.stop-asked" w
    ${IfNot} ${Errors}
      FileWrite $R3 "${SABA_CENTER_CLOSED_BY}"
      FileClose $R3
    ${EndIf}
  ${EndIf}
!macroend

!macro sabaCenterStopWasAsked
  Push $R2
  Push $R3
  ReadEnvStr $R2 LOCALAPPDATA
  !insertmacro sabaCenterStopMarkIn "Saba Center"
  !insertmacro sabaCenterStopMarkIn "TG Sell Automations"
  Pop $R3
  Pop $R2
!macroend

; Never into, and never out of, a folder that holds the data (D253). Installing, updating and
; uninstalling each empty the program's folder, whole: electron-builder's uninstaller ends in
; RMDir /r $INSTDIR, and an update runs the installed copy's uninstaller first. Since 0.2.4 the
; data folder, %LOCALAPPDATA%\Saba Center, has the very name electron-builder gives the
; program's folder inside the one a person chooses to install into, so choosing %LOCALAPPDATA%
; is choosing the data folder itself, and the next update would take the database, the vault
; and the backups with the program. The app never begins its data in the folder it is
; installed in (desktop/datafolder.cjs); this is for data that is there first. A database in
; the folder to install into, or to uninstall from, stops either before anything is put in or
; taken out: this check is the first thing electron-builder's install section and its
; uninstaller do. Unless --delete-app-data was given, which asks for the data to go.
!ifdef BUILD_UNINSTALLER
  !define SABA_CENTER_DATA_IS_HERE "${PRODUCT_NAME}'s data is inside the folder the program is installed in:$\n$INSTDIR\data$\n$\nUninstalling empties that folder, and the data would go with it whatever was answered. Nothing was changed.$\n$\nMove the data folder out of it first, then uninstall again. Ask support if you are not sure."
!else
  !define SABA_CENTER_DATA_IS_HERE "${PRODUCT_NAME} keeps its data in this folder:$\n$INSTDIR$\n$\nThe program cannot be installed into the same folder: an update or an uninstall empties the folder the program is in, and the data would go with it. Nothing was changed.$\n$\nRun the installer again and leave the folder it offers, or choose another."
!endif

!macro sabaCenterDataIsNotHere
  ${If} ${FileExists} "$INSTDIR\data\app.db"
  ${AndIfNot} ${isDeleteAppData}
    MessageBox MB_OK|MB_ICONSTOP "${SABA_CENTER_DATA_IS_HERE}" /SD IDOK
    Quit
  ${EndIf}
!macroend

!macro customCheckAppRunning
  !insertmacro sabaCenterDataIsNotHere
  !insertmacro IS_POWERSHELL_AVAILABLE
  ${GetProcessInfo} 0 $pid $1 $2 $3 $4
  ${if} $3 != "${APP_EXECUTABLE_FILENAME}"
    ${if} ${isUpdated}
      # allow app to exit without explicit kill
      Sleep 300
    ${endIf}

    !insertmacro FIND_PROCESS "${APP_EXECUTABLE_FILENAME}" $R0
    ${if} $R0 == 0
      ${if} ${isUpdated}
        # allow app to exit without explicit kill
        Sleep 1000
        Goto sabaCenterClose
      ${endIf}
      MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION "${SABA_CENTER_IS_OPEN}" /SD IDOK IDOK sabaCenterClose
      Quit

      sabaCenterClose:

      DetailPrint "$(appClosing)"

      !insertmacro sabaCenterServerIsRunning $sabaCenterServerRan
      !insertmacro KILL_PROCESS "${APP_EXECUTABLE_FILENAME}" 0
      # to ensure that files are not "in-use"
      Sleep 300

      # Retry counter
      StrCpy $R1 0

      sabaCenterStillOpen:
        IntOp $R1 $R1 + 1

        !insertmacro FIND_PROCESS "${APP_EXECUTABLE_FILENAME}" $R0
        ${if} $R0 == 0
          # wait to give a chance to exit gracefully
          Sleep 1000
          !insertmacro KILL_PROCESS "${APP_EXECUTABLE_FILENAME}" 1 # 1 = force kill
          !insertmacro FIND_PROCESS "${APP_EXECUTABLE_FILENAME}" $R0
          ${if} $R0 == 0
            DetailPrint `Waiting for "${PRODUCT_NAME}" to close.`
            Sleep 2000
          ${else}
            Goto sabaCenterClosed
          ${endIf}
        ${else}
          Goto sabaCenterClosed
        ${endIf}

        # App likely running with elevated permissions.
        # Ask user to close it manually
        ${if} $R1 > 1
          MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(appCannotBeClosed)" /SD IDCANCEL IDRETRY sabaCenterStillOpen
          Quit
        ${else}
          Goto sabaCenterStillOpen
        ${endIf}

      sabaCenterClosed:
      ${if} $sabaCenterServerRan == 0
        !insertmacro sabaCenterStopWasAsked
      ${endIf}
    ${endIf}
  ${endIf}
!macroend

; Who the app is installed for (D241; install review, installer A5). With perMachine false,
; electron-builder's installer still opened on "Choose Installation Options": anyone who uses
; this computer, or only me. Nobody can judge that here, and the first answer brought a UAC
; prompt for an unknown publisher and an install in Program Files, for nothing: each Windows
; user's data, sign-in and vault are their own under %LOCALAPPDATA% either way. So it installs
; for the Windows user who runs it, and asks nothing. electron-builder's page calls this before
; it shows itself, and skips itself when it is told to install for the current user.
;
; Not while a copy for all users is there: electron-builder removes that copy only when it
; installs for all users itself, so one user's install over it would leave two. And not in the
; uninstaller, where the same page asks which copy to remove when there are two.
!macro customInstallMode
  !ifndef BUILD_UNINSTALLER
    ${If} $hasPerMachineInstallation == "0"
      StrCpy $isForceCurrentInstall "1"
    ${EndIf}
  !endif
!macroend

; What becomes of the data on an uninstall (D241; install review, installer A1). The data
; folder, %LOCALAPPDATA%\Saba Center (desktop/main.cjs, D116; TG Sell Automations until 0.2.4,
; and still that for a copy that has not been started since), holds the database, the
; vault with the Telegram accounts' session files, which sign straight into the accounts, the
; backups unless they are written to a folder of their own, the logs, and the browser data with
; the kept sign-in. The uninstaller removed the program, said that Saba Center had been
; uninstalled, and left all of that with nothing to say so. electron-builder's own
; deleteAppDataOnUninstall cannot help: it deletes %APPDATA%\Saba Center and
; %APPDATA%\tg-sell-automations-desktop, never this folder, and would not ask.
;
; So a real uninstall asks, with No as the answer Enter gives, and when the data is kept says
; where. Never on an update: electron-builder runs the installed copy's uninstaller with
; --updated before it puts the new one in, and the data is what the new one opens. Never when
; nobody is there to answer: a silent uninstall keeps the data, as an update's does. Only when
; the folder is there, read from the variable the app reads, so an uninstall for all users run
; as another account asks about that account's folder or about none. It runs once the app has
; been closed (customCheckAppRunning, above) and before the program's files go.
;
; Unless the uninstall is run with --delete-app-data, electron-builder's own flag for deleting
; the app's data in a scripted uninstall (install review, second round): then the folder is
; deleted without asking, silent or not, as the flag says, so that a PC being handed on can be
; cleared by a script. Without this the flag deleted only the %APPDATA% folders above, which the
; app does not use. An installer run with the flag passes it, in place of --updated, to the
; uninstaller of the copy it replaces, so that install starts on no data, as electron-builder
; means it to -- when that copy is from 0.2.2 on: an older uninstaller does not read the flag.
;
; Never while another copy stays installed (install review, second pass). A copy for all users
; and one for this Windows user can both be there (customInstallMode leaves the question to the
; person when the first is), and both open this same folder: the app reads it from LOCALAPPDATA
; wherever it is installed. Removing one leaves the other, so deleting the data, asked or by
; --delete-app-data, would take the database, the vault and the kept sign-in from under the copy
; that stays. Each copy files where it is installed under the same key, in HKCU or in HKLM, and
; the uninstaller removes its own only after this has run, so both are set exactly when there
; are two. Read from the key itself: the uninstaller's own idea of which copies there are is
; narrowed to the one it was started for (/currentuser or /allusers, from the registered
; UninstallString).
!define SABA_CENTER_DELETE_DATA "Also delete ${PRODUCT_NAME}'s data from this PC?$\n$\n$R2$\n$\nThat folder holds the database, the vault with the Telegram accounts' session files, the backups kept there, the logs and the kept sign-in. Deleted, they cannot be brought back.$\n$\nChoose No to keep them for when ${PRODUCT_NAME} is installed again."
!define SABA_CENTER_DATA_KEPT "${PRODUCT_NAME}'s data was kept, in:$\n$R2$\n$\nInstalled again, ${PRODUCT_NAME} opens it as it was. It holds the Telegram accounts' session files: to remove them from this PC, delete that folder."
!define SABA_CENTER_DATA_NOT_ALL_DELETED "Some of ${PRODUCT_NAME}'s data could not be deleted:$\n$R3$\n$\nA program may still have a file there open. Delete what is left there once nothing is using it."
!define SABA_CENTER_DATA_STILL_USED "${PRODUCT_NAME}'s data was kept, in:$\n$R2$\n$\nAnother copy of ${PRODUCT_NAME} is still installed on this PC and opens the same data. To delete the data as well, uninstall that copy too and choose to delete it then."

; The same question, and the same words afterwards, for two folders: the data folder, and one
; under the app's other name that is there as well (D253). A Yes deletes both, so the question
; names both and says so, and so does what is said when they are kept.
!define SABA_CENTER_DELETE_BOTH "Also delete ${PRODUCT_NAME}'s data from this PC?$\n$\n$R2$\n$R5$\n$\nThere are two folders: the one ${PRODUCT_NAME} uses, named first, and one under its other name, which was left as it was. Yes deletes both. They hold the database, the vault with the Telegram accounts' session files, the backups kept there, the logs and the kept sign-in. Deleted, they cannot be brought back.$\n$\nChoose No to keep them for when ${PRODUCT_NAME} is installed again."
!define SABA_CENTER_BOTH_KEPT "${PRODUCT_NAME}'s data was kept, in:$\n$R2$\n$R5$\n$\nInstalled again, ${PRODUCT_NAME} opens the first as it was and leaves the second as it is. Both can hold the Telegram accounts' session files: to remove them from this PC, delete both folders."

; The data is under the name before: $R2 and $R5 change places, through $R3, which is not
; needed until the registry is read.
!macro sabaCenterTheOldNameHoldsTheData
  StrCpy $R3 $R2
  StrCpy $R2 $R5
  StrCpy $R5 $R3
!macroend

; Deletes the data folder, $R2, and the folder under the app's other name, $R5, when that is
; there as well ($R5 is empty when it is not): a copy that moved its data left none, but one a
; person put back holds session files too, and a PC said to be cleared must not keep them.
; What could not be deleted whole is said by its own path, both when it is both. They are
; gathered in $R3, which has done its work by now: the other copy is looked for before this.
!macro sabaCenterDeleteData
  StrCpy $R3 ""
  RMDir /r "$R2"
  ${If} ${FileExists} "$R2\*.*"
    StrCpy $R3 "$R2"
  ${EndIf}
  ${If} $R5 != ""
    RMDir /r "$R5"
    ${If} ${FileExists} "$R5\*.*"
      ${If} $R3 != ""
        StrCpy $R3 "$R3$\n"
      ${EndIf}
      StrCpy $R3 "$R3$R5"
    ${EndIf}
  ${EndIf}
  ${If} $R3 != ""
    MessageBox MB_OK|MB_ICONEXCLAMATION "${SABA_CENTER_DATA_NOT_ALL_DELETED}" /SD IDOK
  ${EndIf}
!macroend

!macro customUnInstall
  ${IfNot} ${isUpdated}
    Push $R2
    Push $R3
    Push $R4
    Push $R5
    ReadEnvStr $R2 LOCALAPPDATA
    ${If} $R2 != ""
      ; $R2 becomes the data folder and $R5 the folder under the app's other name. The data
      ; folder is the one that holds the database, as the app itself chooses
      ; (desktop/datafolder.cjs): Saba Center when it does, or when neither does and it is
      ; there; else the name it had until 0.2.4, where the data still is while no copy that
      ; moves it has been started. Not simply the one that is there (D253): were the program
      ; installed into %LOCALAPPDATA%\Saba Center, that would be the program's folder, asked
      ; about as the data, while the data under the old name was deleted with nothing said.
      StrCpy $R5 "$R2\TG Sell Automations"
      StrCpy $R2 "$R2\Saba Center"
      ${IfNot} ${FileExists} "$R2\data\app.db"
        ${If} ${FileExists} "$R5\data\app.db"
          !insertmacro sabaCenterTheOldNameHoldsTheData
        ${ElseIfNot} ${FileExists} "$R2\*.*"
          !insertmacro sabaCenterTheOldNameHoldsTheData
        ${EndIf}
      ${EndIf}
      ; The other folder is named, and deleted, only when it is there. And never when it is
      ; the folder this program is installed in: that one is the program, goes with it, and
      ; holds no data (sabaCenterDataIsNotHere stopped the uninstall if it did).
      ${IfNot} ${FileExists} "$R5\*.*"
        StrCpy $R5 ""
      ${ElseIf} $R5 == $INSTDIR
        StrCpy $R5 ""
      ${EndIf}
      ${If} $R2 == $INSTDIR
        StrCpy $R2 $R5
        StrCpy $R5 ""
      ${EndIf}
      ; Nothing is asked, and nothing deleted, without a folder that is there: $R2 is empty
      ; when the only one there was the program's own.
      ${If} $R2 != ""
      ${AndIf} ${FileExists} "$R2\*.*"
        ReadRegStr $R3 HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation
        ReadRegStr $R4 HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation
        ${If} $R3 != ""
        ${AndIf} $R4 != ""
          MessageBox MB_OK|MB_ICONINFORMATION "${SABA_CENTER_DATA_STILL_USED}" /SD IDOK
        ${ElseIf} ${isDeleteAppData}
          !insertmacro sabaCenterDeleteData
        ${ElseIfNot} ${Silent}
          ${If} $R5 == ""
            ${If} ${Cmd} `MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "${SABA_CENTER_DELETE_DATA}" /SD IDNO IDYES`
              !insertmacro sabaCenterDeleteData
            ${Else}
              MessageBox MB_OK|MB_ICONINFORMATION "${SABA_CENTER_DATA_KEPT}" /SD IDOK
            ${EndIf}
          ${Else}
            ${If} ${Cmd} `MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "${SABA_CENTER_DELETE_BOTH}" /SD IDNO IDYES`
              !insertmacro sabaCenterDeleteData
            ${Else}
              MessageBox MB_OK|MB_ICONINFORMATION "${SABA_CENTER_BOTH_KEPT}" /SD IDOK
            ${EndIf}
          ${EndIf}
        ${EndIf}
      ${EndIf}
    ${EndIf}
    Pop $R5
    Pop $R4
    Pop $R3
    Pop $R2
  ${EndIf}
!macroend
