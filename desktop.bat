@echo off
REM Open TG Sell Automations in Chromium Desktop Application Mode.
REM If the server is already listening, launches the standalone desktop window immediately.
REM If the server is not yet running, runs start.bat to bootstrap and launch.
setlocal
cd /d "%~dp0"
title TG Sell Desktop App

if /i "%~1"=="stop" (
    call "%~dp0start.bat" stop
    exit /b %errorlevel%
)
if /i "%~1"=="tunnel" (
    call "%~dp0tunnel.bat" %2 %3
    exit /b %errorlevel%
)
if /i "%~1"=="/tunnel" (
    call "%~dp0tunnel.bat" %2 %3
    exit /b %errorlevel%
)
if /i "%~1"=="--tunnel" (
    call "%~dp0tunnel.bat" %2 %3
    exit /b %errorlevel%
)

REM Check if port 8765 is listening
set "SERVER_UP="
curl.exe -s -f -o nul http://127.0.0.1:8765/api/v1/health >nul 2>&1
if not errorlevel 1 set "SERVER_UP=1"
if not defined SERVER_UP (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$tcp = New-Object Net.Sockets.TcpClient; try { $tcp.Connect('127.0.0.1', 8765); $tcp.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
    if not errorlevel 1 set "SERVER_UP=1"
)
if not defined SERVER_UP (
    echo Starting TG Sell server...
    call "%~dp0start.bat"
    exit /b %errorlevel%
)

REM Server is already up - locate Chromium and launch in app mode
set "CHROMIUM="

REM (0) Check explicit environment override
if defined TGSELL_CHROMIUM_PATH if exist "%TGSELL_CHROMIUM_PATH%" set "CHROMIUM=%TGSELL_CHROMIUM_PATH%"

REM (1) Check in-project portable Chromium distributions (requires chrome.dll)
if not defined CHROMIUM if exist "%~dp0browser\chromium.exe" if exist "%~dp0browser\chrome.dll" set "CHROMIUM=%~dp0browser\chromium.exe"
if not defined CHROMIUM if exist "%~dp0tools\browser\chromium.exe" if exist "%~dp0tools\browser\chrome.dll" set "CHROMIUM=%~dp0tools\browser\chromium.exe"
if not defined CHROMIUM if exist "D:\chromium.exe" if exist "D:\chrome.dll" set "CHROMIUM=D:\chromium.exe"
if not defined CHROMIUM if exist "D:\chromium\chrome.exe" set "CHROMIUM=D:\chromium\chrome.exe"
if not defined CHROMIUM if exist "D:\Sharif\New Best One 65 accounts\browser\chromium.exe" if exist "D:\Sharif\New Best One 65 accounts\browser\chrome.dll" set "CHROMIUM=D:\Sharif\New Best One 65 accounts\browser\chromium.exe"

REM (2) Check Chrome
for %%C in (
    "%ProgramFiles%\Google\Chrome\Application\chrome.exe"
    "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
    "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
) do if not defined CHROMIUM if exist "%%~fC" set "CHROMIUM=%%~fC"

REM (2) Check Edge
for %%E in (
    "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
    "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
    "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"
) do if not defined CHROMIUM if exist "%%~fE" set "CHROMIUM=%%~fE"

REM (3) Check Brave
for %%B in (
    "%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe"
    "%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"
) do if not defined CHROMIUM if exist "%%~fB" set "CHROMIUM=%%~fB"

if defined CHROMIUM (
    start "" "%CHROMIUM%" --app="http://127.0.0.1:8765" --user-data-dir="%LOCALAPPDATA%\tgsell_desktop_profile" --log-level=3 --no-first-run --no-default-browser-check
    start "" /b powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Sleep -Milliseconds 800; try { (New-Object Net.WebClient).UploadString('http://127.0.0.1:8765/api/v1/system/window/strip-frame', '') } catch {}" >nul 2>&1
    exit /b 0
)

REM Fallback to default browser
start http://127.0.0.1:8765
exit /b 0
