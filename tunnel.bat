@echo off
REM A public HTTPS tunnel to TG Sell Automations -- Cloudflare Tunnel, or ngrok.
REM
REM Lets a friend or partner anywhere deliver accounts through the upload portal or the API with
REM their key, with no port forwarding. The tunnel only carries traffic: since 2026-10-19 the app
REM lets in a tunnel it has been told about and nothing else -- another device reaches only the
REM delivery routes, with a key -- so starting one here is half the job. The other half is in the
REM app: Settings -> API keys.
REM
REM   tunnel.bat            Cloudflare if it is installed, else ngrok, else offer to install one
REM   tunnel.bat cf         Cloudflare Tunnel (cloudflared)
REM   tunnel.bat ngrok      ngrok
setlocal
cd /d "%~dp0"
chcp 65001 >nul
title TG Sell Remote Tunnel (Cloudflare / ngrok)

REM The port, by start.bat's rule: TGSELL_PORT from this window, else from .env, else 8765.
call :resolve_port

echo.
echo ===============================================================================
echo   TG Sell Automations - Public HTTPS Reverse Tunnel Launcher
echo ===============================================================================
echo.
echo   This opens a secure public HTTPS tunnel to this machine's TG Sell server
echo   (port %PORT%), so partners anywhere can deliver Telegram accounts through the
echo   upload portal or with an API key.
echo.

curl.exe -s -f -o nul http://127.0.0.1:%PORT%/api/v1/health >nul 2>&1
if errorlevel 1 (
    echo   [!] TG Sell does not answer on port %PORT% yet. Start it ^(start.bat^) in
    echo       another window -- the tunnel can open first, and carries nothing until then.
    echo.
)

set "CLOUDFLARED="
set "NGROK="
call :find_tools

if /i "%~1"=="ngrok" goto :want_ngrok
if /i "%~1"=="/ngrok" goto :want_ngrok
if /i "%~1"=="--ngrok" goto :want_ngrok
if /i "%~1"=="cf" goto :want_cloudflared
if /i "%~1"=="cloudflare" goto :want_cloudflared
if /i "%~1"=="cloudflared" goto :want_cloudflared

REM No word: Cloudflare first -- free, no account, no bandwidth cap, no warning page in front of
REM the portal -- then ngrok, then an offer to install Cloudflare.
if defined CLOUDFLARED goto :run_cloudflared
if defined NGROK goto :run_ngrok
goto :install_prompt

:want_cloudflared
if defined CLOUDFLARED goto :run_cloudflared
echo   [!] cloudflared was not found -- not on PATH, not in tools\, not in this folder.
goto :install_prompt

:want_ngrok
if defined NGROK goto :run_ngrok
echo   [!] ngrok was not found -- not on PATH, not in tools\, not in this folder.
goto :manual_instructions

:run_cloudflared
echo   [+] Starting a Cloudflare Quick Tunnel to port %PORT%  ^(%CLOUDFLARED%^)
echo.
echo   -------------------------------------------------------------------------
echo   When it prints a https://....trycloudflare.com link, copy it. In the app:
echo     Settings -^> API keys -^> Remote access -^> Set up a tunnel -^> paste it -^> Save
echo   The app lets in only a tunnel it has saved. A quick tunnel gets a new link
echo   every time it starts, so save the new one each time.
echo   -------------------------------------------------------------------------
echo.
"%CLOUDFLARED%" tunnel --url http://127.0.0.1:%PORT%
goto :done

:run_ngrok
echo   [+] Starting an ngrok HTTP tunnel to port %PORT%  ^(%NGROK%^)
echo.
echo   -------------------------------------------------------------------------
echo   The app sees a running ngrok by itself, and offers it rather than trusting it:
echo     Settings -^> API keys -^> Set up a tunnel -^> Use the running ngrok
echo   -------------------------------------------------------------------------
echo.
"%NGROK%" http %PORT%
goto :done

:install_prompt
echo.
echo   Neither cloudflared nor ngrok is on this machine.
echo.
echo   Cloudflare Tunnel is the one to have: free, unlimited bandwidth, no warning
echo   page in front of the portal, and no sign-up for a quick tunnel.
echo.
choice /C YN /M "  Install Cloudflare Tunnel now with winget"
if errorlevel 2 goto :manual_instructions

echo.
echo   Running: winget install --id Cloudflare.cloudflared -e --accept-source-agreements --accept-package-agreements
winget install --id Cloudflare.cloudflared -e --accept-source-agreements --accept-package-agreements
if errorlevel 1 (
    echo.
    echo   [X] winget did not install it ^(cancelled, or winget is missing^).
    goto :manual_instructions
)
echo.
echo   [OK] Cloudflare Tunnel is installed.
echo.
REM winget changes PATH for new windows, not for this one -- look again where it can be seen.
call :find_tools
if defined CLOUDFLARED goto :run_cloudflared
echo   Close this window, open a new one, and run tunnel.bat again.
pause
goto :done

:manual_instructions
echo.
echo   -------------------------------------------------------------------------
echo   By hand:
echo   -------------------------------------------------------------------------
echo   1. Cloudflare Tunnel ^(recommended^):
echo      https://github.com/cloudflare/cloudflared/releases
echo      Put cloudflared.exe in tools\ ^(or on PATH^), then run tunnel.bat again.
echo.
echo   2. ngrok:
echo      https://ngrok.com/download
echo      Put ngrok.exe in tools\ ^(or on PATH^), then run: tunnel.bat ngrok
echo   -------------------------------------------------------------------------
echo.
pause

:done
exit /b 0


:find_tools
REM PATH, then tools\, then this folder -- the same three places for both, and the exes in the
REM project are gitignored, so a downloaded one never reaches the repository.
for %%X in (cloudflared.exe) do if not defined CLOUDFLARED if not "%%~$PATH:X"=="" set "CLOUDFLARED=%%~$PATH:X"
if not defined CLOUDFLARED if exist "%~dp0tools\cloudflared.exe" set "CLOUDFLARED=%~dp0tools\cloudflared.exe"
if not defined CLOUDFLARED if exist "%~dp0cloudflared.exe" set "CLOUDFLARED=%~dp0cloudflared.exe"
for %%X in (ngrok.exe) do if not defined NGROK if not "%%~$PATH:X"=="" set "NGROK=%%~$PATH:X"
if not defined NGROK if exist "%~dp0tools\ngrok.exe" set "NGROK=%~dp0tools\ngrok.exe"
if not defined NGROK if exist "%~dp0ngrok.exe" set "NGROK=%~dp0ngrok.exe"
goto :eof

:resolve_port
REM start.bat's rule, kept beside it: a tunnel.bat started on its own has no start.bat to ask.
set "PORT=8765"
if defined TGSELL_PORT (
    set "PORT=%TGSELL_PORT%"
    goto :eof
)
if not exist ".env" goto :eof
for /f "usebackq eol=# tokens=1,* delims== " %%A in (".env") do if /i "%%A"=="TGSELL_PORT" set "PORT=%%~B"
goto :eof
