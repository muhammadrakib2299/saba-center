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
;
; Defining customCheckAppRunning takes electron-builder's check out of its
; allowOnlyOneInstallerInstance.nsh, with the two lines it needs, which are here instead. The
; close below is its own loop, unchanged.
;
; ASCII only: NSIS reads this file in the build machine's code page.

!include "LogicLib.nsh"
!include "getProcessInfo.nsh"
Var pid

!ifdef BUILD_UNINSTALLER
  !define SABA_CENTER_IS_OPEN "${PRODUCT_NAME} is open, and it will be closed to uninstall it.$\n$\nBackground work stops.$\n$\nClick OK to close it, or Cancel to leave it open."
  !define SABA_CENTER_CLOSED_BY "closed by the uninstaller"
!else
  !define SABA_CENTER_IS_OPEN "${PRODUCT_NAME} is open, and it will be closed to update it.$\n$\nBackground work stops. An import or a clear carries on when ${PRODUCT_NAME} next opens; a selling run is not started again by itself.$\n$\nClick OK to close it, or Cancel to leave it open."
  !define SABA_CENTER_CLOSED_BY "closed by the installer"
!endif

; The mark, in the app's data folder: %LOCALAPPDATA%\TG Sell Automations\data, as
; desktop/main.cjs makes it (D116). Only into a folder that is there: none is no app that ever
; ran, and nothing to give an attempt back to. What it says is never read; that it is there is
; the whole of it.
!macro sabaCenterStopWasAsked
  Push $R2
  Push $R3
  ReadEnvStr $R2 LOCALAPPDATA
  ${If} ${FileExists} "$R2\TG Sell Automations\data\*.*"
    ClearErrors
    FileOpen $R3 "$R2\TG Sell Automations\data\worker.stop-asked" w
    ${IfNot} ${Errors}
      FileWrite $R3 "${SABA_CENTER_CLOSED_BY}"
      FileClose $R3
    ${EndIf}
  ${EndIf}
  Pop $R3
  Pop $R2
!macroend

!macro customCheckAppRunning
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
      !insertmacro sabaCenterStopWasAsked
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
