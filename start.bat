@echo off
REM Start Saba Center on any Windows machine, including one that has never run it.
REM
REM One file does the whole of it (since 2026-11-09, when run.cmd was folded in here): it
REM establishes that Python and Node are on this machine at all -- and fetches them when they are
REM not -- then matches the virtualenv to requirements.txt and the interface's packages to their
REM lockfile, rebuilds the interface when the source has moved past the build, fetches TG Lab's
REM tools, and serves -- and serving brings the database up to date first (:engine).
REM
REM The first version of it asked PATH and nothing else -- `python`, `py`, `python3` -- and read
REM silence as "Python is not installed". On Windows that reading is wrong more often than it is
REM right. python.org's installer leaves "Add python.exe to PATH" unticked by default and most
REM people leave it alone; the interpreter then sits in %LOCALAPPDATA%\Programs\Python\Python312
REM working perfectly, and PATH has never heard of it. Worse, all three names still resolve --
REM to the App Execution Aliases Windows ships in WindowsApps, zero-byte stubs that advertise
REM the Microsoft Store and exit. So a machine with a working Python was told to install Python,
REM and the only way out it was offered was to reinstall the thing it already had.
REM
REM So PATH is now the first place looked and not the only one. After it come the launcher at
REM its own two locations, the registry keys the installers write, and the folders they actually
REM use. A machine that has Python anywhere is found to have it. Only when all of that comes up
REM empty is anything downloaded.
REM
REM And then it is done, not offered (since 2026-11-03, the operator: "when user click that file
REM then automatically download all the things to run the project"). The click on this file is
REM the instruction: a machine with no Python gets Python %PY_VERSION% from python.org, installed
REM for this user; one with no Node gets a portable Node unpacked into .tools\node; then the
REM virtual environment, the packages, the interface's packages and build, TG Lab's tools, and the
REM app itself -- each step saying what it is doing, none of them asking. What is fetched is
REM checked before it is used: the Python installer for the Python Software Foundation's own
REM Authenticode signature, the Node archive against the SHASUMS256.txt nodejs.org publishes
REM beside it -- the same rule tools_setup.py applies to every tool it fetches. A download that
REM fails the check is deleted, never run. TGSELL_AUTO_INSTALL=false, set in this window, asks
REM before each download, as this file did until then; the one thing still asked is Windows' own
REM Administrator prompt, which is Windows' to ask.
REM
REM Nothing here reads a file of settings (since 2026-11-12, the operator: "don't keep any env,
REM make automatically handle all the things"). There is no .env: what an operator changes is
REM kept in the app's database and changed in the app, and the one choice this file needs before
REM the app runs -- whether to ask for Administrator rights -- it asks of preflight, which reads
REM that row (:resolve_run_as_admin). A .env still lying in this folder is said at every start,
REM by the names of what is in it, and nothing is taken from it (docs/env.md).
REM
REM While the sign-in server is closed (since 2026-12-22, D261): people sign in through Saba
REM MoBeLa's gateway, and on the day its server was switched off a new PC could not be signed in
REM to at all. So the app asks, as it starts, whether that server answers. When it does not, and
REM nobody on this PC was ever vouched for by it, the app checks the sign-in itself -- local mode
REM -- and `start.bat local` asks for that on a PC where it does not happen by itself
REM (:resolve_local_mode, app\server\services\local_mode.py).
REM
REM And a start that takes minutes shows that it is alive (the same day). The packages and the
REM build ran silenced under "starting project very soon", for eleven minutes and then seven; the
REM window looked dead, was clicked to see, and a click in a console window holds everything that
REM writes to it until Esc is pressed. Each long step runs under app.server.launch_step now: it
REM counts the time, shows the step's newest line, keeps all of it in a log under %TEMP%, and
REM keeps a click from holding the window -- as the tools' download and the app itself do.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

REM Started again by :run_as_admin, now as Administrator? A start through Windows' prompt begins
REM with a fresh environment, so first take back the TGSELL_ settings the first window had -- the
REM port among them -- before anything below reads one.
if /i "%~1"=="admin" call :take_forwarded_env "%~2"

REM The port every launcher and the app agree on (:resolve_port): TGSELL_PORT from this window,
REM else 8765 -- the same two places the app looks, and no third. When this file read a port
REM the app did not (a .env the server had stopped reading), it called a running app "not
REM running" and started a second one, which refused with "another instance is already running".
call :resolve_port

REM The PowerShell this file shells out to -- for the port probe, the Administrator prompt, the
REM signature check and the fallbacks -- chosen once (:find_powershell): PowerShell 7 (pwsh) when
REM it is installed and runs, else Windows PowerShell 5.1, else none. On 2026-11-09 a machine's
REM 5.1 was found broken ("Loading managed Windows PowerShell failed with error 80070002") while
REM pwsh worked; every call below used to assume 5.1 and read its crash as success.
call :find_powershell

REM The verbs (`start.bat help` lists them). desktop.bat forwards its words here, so each
REM is written once. With none, this starts the app -- or opens its window if it already runs,
REM after restarting it when this folder holds newer code than it runs (:check_code).
if /i "%~1"=="stop" goto :stop_server
if /i "%~1"=="/stop" goto :stop_server
if /i "%~1"=="--stop" goto :stop_server
if /i "%~1"=="open" goto :open_verb
if /i "%~1"=="/open" goto :open_verb
if /i "%~1"=="--open" goto :open_verb
if /i "%~1"=="status" goto :status_verb
if /i "%~1"=="/status" goto :status_verb
if /i "%~1"=="--status" goto :status_verb
if /i "%~1"=="help" goto :usage
if /i "%~1"=="/help" goto :usage
if /i "%~1"=="--help" goto :usage
if /i "%~1"=="-h" goto :usage
if "%~1"=="/?" goto :usage

if not defined TGSELL_WINDOW_CONFIGURED (
    mode con: cols=86 lines=28
    title Saba Center
    set "TGSELL_WINDOW_CONFIGURED=1"
)

REM Relaunched elevated by the app's "Restart as Administrator" button? Step past the normal
REM "already running" shortcut and wait for the standard-user instance to free the port first.
if /i "%~1"=="elevated" goto :elevated_restart

REM `start.bat restart`: stop the running app, then start it the way a click does. A click
REM restarts it by itself when this folder holds newer code (:check_code); this is for when
REM it should simply start again -- after choosing to start without Administrator rights, say.
if /i "%~1"=="restart" goto :restart_verb
if /i "%~1"=="/restart" goto :restart_verb
if /i "%~1"=="--restart" goto :restart_verb

REM `start.bat local`: start it -- or start it again -- with the sign-in checked on this PC, for
REM while the sign-in server is closed (D261, :local_verb).
if /i "%~1"=="local" goto :local_verb
if /i "%~1"=="/local" goto :local_verb
if /i "%~1"=="--local" goto :local_verb

goto :normal_running_check

:elevated_restart
REM The standard-user instance is stepping aside; wait for it to free the port, then fall
REM through and start a fresh server -- this one with Administrator rights. If it never frees
REM (operator cancelled something), give up after 40 tries and continue anyway. A question that
REM runs out of time (28), or is cut off (52, 56), is a server still there: ask again.
REM
REM An app that `start.bat local` started says so as it asks for this (`elevated local`): this
REM window's environment is new, and the word would be lost with the old one (D261).
if /i "%~2"=="local" set "TGSELL_LOCAL_MODE=always"
echo.
echo   Restarting Saba Center as Administrator...
for /l %%i in (1,1,40) do (
    curl.exe -s -f -o nul --max-time 5 http://127.0.0.1:%PORT%/api/v1/health >nul 2>&1
    if errorlevel 1 if not errorlevel 28 goto :after_running_check
    call :sleep_1s
)
goto :after_running_check

:normal_running_check
REM Already running? Then its window opens -- unless this folder holds newer code than the
REM server runs (:check_code), when the server is restarted first. Until 2026-11-09 the window
REM always just opened: after an update that was the old version, new routes answering 404 and
REM new screens never built, and the only way to the update was to stop the app by hand. A
REM server that gives no clear answer -- still starting, or busy -- keeps that way: its window opens.
call :is_running
if defined NOT_OURS goto :not_ours
if not defined SERVER_UP goto :ask_for_admin
call :check_code
if "%CODE_STATE%"=="update" goto :restart_for_update
if "%CODE_STATE%"=="busy" goto :update_while_busy
echo.
echo   Saba Center is already running on http://127.0.0.1:%PORT%
echo   Opening existing running project window...
echo.
call :open_window
exit /b 0

:update_while_busy
REM A restart ends a live sell run, so this one is the operator's to make. No answer in 30
REM seconds keeps the run going -- and so does no console to answer in: choice then exits 255.
echo.
echo   Saba Center is running an older version than this folder, and a sell run
echo   is in progress. Restarting now would end that run.
echo.
choice /c YN /n /t 30 /d N /m "  Restart it now anyway? Y or N -- N in 30 seconds: "
if errorlevel 2 goto :keep_running_version
goto :restart_for_update

:keep_running_version
echo.
echo   Opening the running window. Run start.bat again after the run to load the update.
echo.
call :open_window
exit /b 0

:local_verb
REM A TGSELL_ name, so that it travels to the Administrator window with the others
REM (:run_as_admin) and :engine hands it to the app (:resolve_local_mode). An app that is running
REM is started again: where people sign in is decided once, as it starts.
set "TGSELL_LOCAL_MODE=always"
goto :restart_verb

:restart_verb
call :is_running
if defined NOT_OURS goto :not_ours
if not defined SERVER_UP goto :ask_for_admin
echo.
echo   [●] Restarting Saba Center...
goto :restart_running_server

:restart_for_update
echo.
echo   [●] This folder holds a newer version than the running app. Restarting it...

:restart_running_server
call :stop_and_wait
if not "%STOP_RESULT%"=="stopped" goto :restart_refused
echo   [✓] Stopped. Starting it again...
echo.
goto :ask_for_admin

:restart_refused
echo   [!] It did not stop, so the running version stays open. Close it from its own
echo       window, then run start.bat again.
echo.
call :open_window
exit /b 1

:ask_for_admin
REM Full access from the first click: ask Windows for Administrator rights before anything starts.
REM Not in the window :run_as_admin started -- it has them, and asking again could only loop.
set "HANDED_TO_ADMIN="
if /i not "%~1"=="admin" call :run_as_admin
if defined HANDED_TO_ADMIN exit /b 0

:after_running_check
REM What gets fetched for a machine that has neither. Bump these two lines and nothing else.
set "PY_VERSION=3.12.10"
set "NODE_VERSION=v22.20.0"

REM Fetch them without asking (the default), or ask first (TGSELL_AUTO_INSTALL=false).
call :resolve_auto_install

REM One scratch file, reused by every probe below and deleted after each. The answers are taken
REM through a file rather than `for /f ('...')` because a candidate can be a quoted absolute
REM path with spaces in it, and cmd's rules for a command line that begins with a quote inside
REM a for/f are a trap this does not need to walk into.
set "PROBE=%TEMP%\tgsell-probe-%RANDOM%.txt"

REM Read once, here, where a parenthesis in the name cannot land inside an if block.
set "PF86=%ProgramFiles(x86)%"

set "PY_ARCH=amd64"
set "NODE_ARCH=x64"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" (
    set "PY_ARCH=arm64"
    set "NODE_ARCH=arm64"
)

REM --- Python ------------------------------------------------------------------------------
set "PYTHON="
set "PYVER="
set "PYNAME="
set "PYSEEN="

REM The environment an earlier start made answers first (:take_venv). The PC is searched only
REM when there is none or it no longer runs: on a PC whose PATH holds a newer Python than this
REM project takes, that search was twenty seconds of every start.
call :take_venv
if not defined PYTHON call :find_python
if not defined PYTHON call :offer_python
if not defined PYTHON goto :no_python

REM --- Node --------------------------------------------------------------------------------
REM Node builds the interface, and the interface is the app as far as the operator is concerned.
REM This includes the Imports drag-and-drop delivery workflow, note field, Incoming Deliveries
REM review card, and the upload link on Settings -> API keys.
REM dist/ is gitignored, so a fresh clone has never had one -- which makes Node a hard
REM requirement on exactly the machine this file exists for. Where a build is already present it
REM is only a warning: :engine may still decide to rebuild it, but preflight owns that question
REM and a stale interface at least starts.
set "NODE="
set "NODEVER="
set "NODESEEN="

call :find_node
if defined NODE goto :node_ok
call :offer_node
if defined NODE goto :node_ok
if exist "app\web\dist\index.html" goto :node_stale
goto :no_node

:node_stale
echo   [!] Node.js was not found, but a built interface is already here, so this will start.
echo       If the app reports that the interface is out of date, install Node.js from
echo       https://nodejs.org and run this again.
echo.
:node_ok

%PYTHON% -m app.server.banner --py "%PYNAME%" --node "%NODEVER%" --port "%PORT%"
set "TGSELL_BANNER_SHOWN=1"

REM --- First run ---------------------------------------------------------------------------
REM The virtualenv is created with the interpreter that has just been proved to run Python --
REM never with a bare `python`, the very name that may be the stub, or may be nothing at all on a
REM machine whose Python was found in a folder (run.cmd used to, which is one reason it is gone).
REM
REM The requirements are installed here as well, rather than left to :engine's `preflight deps`
REM to notice. Both routes work and both install the same file; the difference is what a person
REM launching this for the first time reads. preflight would greet them with twenty lines of
REM "Dependencies do not match requirements.txt", which is accurate and looks exactly like a
REM fault. On every later start the virtualenv is already there, this block is skipped, and
REM preflight goes back to being the thing that catches real drift.
REM A .venv built on a Python outside 3.12-3.14 (an earlier run took any 3.12+, so 3.15 got in)
REM fails the same check as one whose Python is gone: it is rebuilt on the one found above.
if not exist ".venv\Scripts\python.exe" goto :create_venv
.venv\Scripts\python.exe -c "import sys; sys.exit(0 if (3, 12) <= sys.version_info[:2] <= (3, 14) else 1)" >nul 2>&1
if %errorlevel% EQU 0 goto :ready
echo   [!] The existing Python environment is stale; rebuilding it...
echo       Its Python is missing, or is a version this project does not support. The project
echo       will recreate .venv with Python %PYNAME%; no system Python is modified.
rmdir /s /q ".venv"

:create_venv
echo   [●] Setting this PC up for the first time. It downloads the packages and builds the
echo       interface: 10 to 30 minutes in all, most of it downloading. Each step below shows
echo       its time as it runs. Leave this window open.
echo.
%PYTHON% -m app.server.launch_step --say "Making the Python environment" --usually "under a minute" --log "%TEMP%\tgsell-venv.log" -- %PYTHON% -m venv .venv
if not exist ".venv\Scripts\python.exe" goto :venv_failed

.venv\Scripts\python.exe -m app.server.launch_step --say "Updating pip" --usually "under a minute" --log "%TEMP%\tgsell-pip.log" -- .venv\Scripts\python.exe -m pip install --upgrade pip --disable-pip-version-check --no-color --progress-bar off
.venv\Scripts\python.exe -m app.server.launch_step --say "Installing the Python packages" --usually "2 to 12 minutes" --log "%TEMP%\tgsell-pip.log" --again-if "Permission denied" --again-with=--no-cache-dir --again-say "without pip's saved downloads" -- .venv\Scripts\python.exe -m pip install -r requirements.txt --disable-pip-version-check --no-color --progress-bar off
if %errorlevel% NEQ 0 goto :pip_failed
echo.

:ready
REM --- The engine (run.cmd until 2026-11-09, folded in here so there is one file to click) ----
REM Everything a start after the first needs, on every start: the virtualenv matched to
REM requirements.txt and node_modules to package-lock.json, the interface rebuilt when the source
REM has moved past it, TG Lab's tools fetched, and serve. preflight is where each question is
REM answered; :engine only acts on its answers. Any Node found off PATH was prepended to PATH by
REM :take_node, so the `npm ci` and `npm run build` below find npm without searching.
REM
REM One statement, so that nothing of this file is read after the app has run (:engine's end).
REM `call exit /b %%errorlevel%%` and not a bare `exit /b`: after `&`, on the file's own level,
REM that one ends the file with 0 whatever the app's exit code was (cmd.exe, tried 2026-12-22).
REM `call` reads the code when it runs, not when the line was read.
call :engine & call exit /b %%errorlevel%%


:engine
REM The pre-commit hook (the secret scan and the formatter, on what is staged) lives in
REM .githooks and is active only once the clone points at it. Pointed here, on every start,
REM so it is never opt-in: idempotent when already set, skipped where this is not a clone.
if exist ".git" git config core.hooksPath .githooks >nul 2>&1

REM The virtualenv must match the manifest, not merely contain something.
.venv\Scripts\python.exe -m app.server.preflight deps >nul 2>&1
if %errorlevel% NEQ 0 call :install_deps

REM node_modules is gitignored too, and was installed only when it was absent.
.venv\Scripts\python.exe -m app.server.preflight modules >nul 2>&1
if %errorlevel% NEQ 0 call :install_modules

REM dist/ is gitignored, so a fresh clone has none -- and a pull leaves an existing build behind.
.venv\Scripts\python.exe -m app.server.preflight ui >nul 2>&1
if %errorlevel% NEQ 0 call :build_ui

REM npm names the window after itself ("npm ci") and leaves it so.
title Saba Center

REM A .env (or env, env.txt, .env.txt) left in this folder is not read. preflight says so in
REM its own words -- which file, and the names of the settings in it, never a value -- and
REM says nothing at all when there is no such file. Nothing is taken from it.
.venv\Scripts\python.exe -m app.server.preflight settings

REM TG Lab's tools -- the portable Chromium for this window, Telegram Portable and its APK, ADB,
REM scrcpy -- are not in git. A missing one is downloaded from its maker and checked (signature
REM or checksum) before it is used; one that is here is skipped in a moment. It never stops a
REM start: a tool that fails says why and is tried again next time. TGSELL_TOOLS_AUTOSETUP=false
REM skips it all (docs/OPERATIONS.md section 11, docs/env.md).
.venv\Scripts\python.exe -m app.server.tools_setup

REM Every start opens the app in its own Chromium window (TGSELL_OPEN_DESKTOP_APP) -- the portable
REM one in browser\ first -- and no browser tab: a tab opens only when no Chromium window can, or
REM with TGSELL_OPEN_BROWSER=true set in this window (docs/env.md).
REM
REM D115: there is no account of the app's own to make. People sign in with their Saba MoBeLa
REM account, checked by the sign-in server (TGSELL_CENTER_URL); the first sign-in on a PC also
REM makes the vault and shows its recovery key once. The app says which way people sign in on
REM this start, once it has asked whether that server answers (D261, :resolve_local_mode).
call :resolve_local_mode
echo   [●] Starting Saba Center. Its window opens in a moment...
echo.
REM The app, and the last thing this file does -- in ONE statement, on purpose. cmd.exe reads a
REM batch file as it goes, by its place in the file. A window stays here for as long as the app
REM runs, and an update (a pull, a new copy of the folder) replaces this file meanwhile; when
REM the app then stopped, the window went on reading the new file from the old place, and ran
REM whatever stood there (proved on 2026-12-22: thousands of lines of it). A statement is read
REM whole before any of it runs, so everything that follows the app is in this one, and each
REM way out of it ends the file. No line may be added after it, in :engine or in :ready.
REM
REM If serve ends in an error -- most often "another instance is already running", which would
REM otherwise close this window before the message can be read -- the window is kept open.
REM `exit /b` with no number hands serve's own exit code back to :ready, which %errorlevel%
REM could not: inside a block it is read before the app has run. Neither echo nor pause
REM changes it.
.venv\Scripts\python.exe -m app.server.cli serve --open --local "%LOCAL_MODE%" && exit /b 0 || (
  echo.
  echo Saba Center stopped. If the message above says another instance is already running,
  echo close that window ^(or stop that process^) first, then run this again.
  echo.
  pause
  exit /b
)


:install_deps
REM An environment whose own pip does not run was cut short as it was made: the window of a
REM first start closed half-way (2026-12-22). Installing into it failed on every start after,
REM blamed on the internet, and the app then stopped at "No module named sqlalchemy". It is
REM made again first (:remake_venv).
REM
REM A start as Administrator leaves in pip's cache a package it built that a start with
REM standard rights may not read (pyaes, 2026-12-22): every install after it stopped at
REM "Permission denied". That failure, and no other, is tried once more without the cache
REM (--again-if); the cache stays what makes every other install quick.
.venv\Scripts\python.exe -m pip --version >nul 2>&1
if %errorlevel% NEQ 0 call :remake_venv
.venv\Scripts\python.exe -m app.server.launch_step --say "Installing the Python packages" --usually "a few minutes" --log "%TEMP%\tgsell-pip.log" --again-if "Permission denied" --again-with=--no-cache-dir --again-say "without pip's saved downloads" -- .venv\Scripts\python.exe -m pip install -r requirements.txt --disable-pip-version-check --no-color --progress-bar off
if %errorlevel% NEQ 0 (
  echo   [!] Could not update Python dependencies from requirements.txt.
  echo       The lines above say why. If it is the connection, run start.bat again.
  echo.
)
goto :eof


:remake_venv
REM By another Python than .venv's own: Windows does not delete a program that is running, so
REM that one cannot clear the folder it stands in. :take_venv may have taken exactly it.
echo   [!] An earlier start was closed before the Python environment was finished.
echo       Making .venv again. Nothing outside this folder changes.
set "PYTHON="
call :find_python
if not defined PYTHON call :offer_python
if not defined PYTHON (
  echo   [!] No other Python was found to make it with. Delete the .venv folder and run
  echo       start.bat again.
  echo.
  goto :eof
)
%PYTHON% -m app.server.launch_step --say "Making the Python environment again" --usually "under a minute" --log "%TEMP%\tgsell-venv.log" -- %PYTHON% -m venv --clear .venv
goto :eof


:install_modules
call :find_npm
if not defined NPM_EXEC (
  echo   [!] The interface packages need installing, but npm was not found. https://nodejs.org
  goto :eof
)
call :npm_ci
set "NPM_STATUS=%errorlevel%"
if %NPM_STATUS% NEQ 0 (
  echo   [!] Could not install interface packages ^(npm exit %NPM_STATUS%^).
  echo       The app will still try to start with any existing build.
  echo.
)
goto :eof


:build_ui
call :find_npm
if not defined NPM_EXEC (
  echo   [!] The interface has changed, but npm was not found to rebuild it.
  echo       Serving the existing build. Install Node from https://nodejs.org to update.
  echo.
  goto :eof
)
if not exist "app\web\node_modules" call :npm_ci
.venv\Scripts\python.exe -m app.server.launch_step --say "Building the interface" --usually "1 to 5 minutes" --log "%TEMP%\tgsell-web-build.log" --in app\web -- %NPM_EXEC% run build
set "BUILD_STATUS=%errorlevel%"
if %BUILD_STATUS% neq 0 (
  echo   [!] The interface was not built, so the app starts with the screens it had -- on a
  echo       new PC, none. The API still works: http://127.0.0.1:%PORT%/api/docs
  echo.
)
goto :eof


:npm_ci
REM The interface's packages exactly as package-lock.json says, in app\web. `npm
REM install` resolves the tree and writes the lockfile -- the npm 10 that ships with the
REM portable Node drops fields Dependabot's npm 11 wrote, so a first start left it modified
REM (docs/TODO.md, 2026-11-09). `npm ci` installs the lock as it is and never writes it.
REM `install` is only the fallback, for a lock that no longer matches package.json, so a
REM start is never stopped by it. The exit code is read as a number, as everywhere here.
REM `--loglevel http` names each package as it is fetched, which is the line the step shows.
.venv\Scripts\python.exe -m app.server.launch_step --say "Installing the interface's packages" --usually "2 to 8 minutes" --log "%TEMP%\tgsell-npm.log" --in app\web -- %NPM_EXEC% ci --no-fund --no-audit --loglevel http
if %errorlevel% NEQ 0 .venv\Scripts\python.exe -m app.server.launch_step --say "Installing them again, the slower way" --usually "2 to 8 minutes" --log "%TEMP%\tgsell-npm.log" --in app\web -- %NPM_EXEC% install --no-fund --no-audit --loglevel http
goto :eof


:find_npm
REM npm.cmd beside the node.exe :take_node put on PATH, else whatever `npm` PATH knows; neither
REM is an answer too, and each caller says what it cannot do without one. The exit code is read
REM as a number, the rule every probe in this file follows.
set "NPM_EXEC="
if not defined NODE goto :eof
where npm.cmd >nul 2>nul
if %errorlevel% EQU 0 set "NPM_EXEC=npm.cmd"
if defined NPM_EXEC goto :eof
where npm >nul 2>nul
if %errorlevel% EQU 0 set "NPM_EXEC=npm"
goto :eof


:open_window
REM A running server opens its own window first (POST /system/window/open), so the window has the
REM server's rights. Since 2026-10-21 those are Administrator's, and a Chromium started from this
REM standard-rights window could not hand its URL to the elevated one already open -- Windows drops
REM a message from lower rights to higher. The lookup below is the fallback: a server with no
REM Chromium to open (503), one still starting, or one too old to know the route.
curl.exe -s -f -o nul -X POST http://127.0.0.1:%PORT%/api/v1/system/window/open >nul 2>&1
if not errorlevel 1 goto :eof

REM The one place a launcher looks for a browser to open the app in -- desktop.bat comes here
REM through `start.bat open` rather than keeping a copy of this list, which had drifted
REM apart. The order is the app's own (cli.py `_find_chromium_candidates`): TGSELL_CHROMIUM_PATH;
REM the portable Chromium this project ships (browser\ is a link to tools\browser\); a portable
REM one at a drive's root, whole -- chrome.dll beside it; then Chrome, Edge and Brave.
set "CHROMIUM="
set "OWN_CHROMIUM="
if defined TGSELL_CHROMIUM_PATH if exist "%TGSELL_CHROMIUM_PATH%" set "CHROMIUM=%TGSELL_CHROMIUM_PATH%"
REM The project's own: chromium.exe as shipped, or chrome.exe -- the name in Google's Chromium
REM builds, which the first start downloads into tools\browser\ on a new PC (tools_setup).
for %%P in ("%~dp0browser" "%~dp0tools\browser") do if not defined CHROMIUM if exist "%%~P\chromium.exe" if exist "%%~P\chrome.dll" set "CHROMIUM=%%~P\chromium.exe"
for %%P in ("%~dp0browser" "%~dp0tools\browser") do if not defined CHROMIUM if exist "%%~P\chrome.exe" if exist "%%~P\chrome.dll" set "CHROMIUM=%%~P\chrome.exe"
if defined CHROMIUM if not defined TGSELL_CHROMIUM_PATH set "OWN_CHROMIUM=1"
for %%P in ("D:\chromium.exe" "D:\chromium\chrome.exe" "C:\chromium.exe" "C:\chromium\chrome.exe") do if not defined CHROMIUM if exist "%%~P" if exist "%%~dpPchrome.dll" set "CHROMIUM=%%~P"
for %%C in (
    "%ProgramFiles%\Google\Chrome\Application\chrome.exe"
    "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
    "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
) do if not defined CHROMIUM if exist "%%~fC" set "CHROMIUM=%%~fC"

for %%E in (
    "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
    "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
    "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"
) do if not defined CHROMIUM if exist "%%~fE" set "CHROMIUM=%%~fE"

for %%B in (
    "%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe"
    "%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"
) do if not defined CHROMIUM if exist "%%~fB" set "CHROMIUM=%%~fB"

REM Google's own Chromium builds carry no API keys and put a bar across the window saying so;
REM a key set to "no" is one Chromium does not ask about. The project's Chromium only
REM (cli.py chromium_env): an installed Chrome or Edge keeps its own.
if defined OWN_CHROMIUM (
    set "GOOGLE_API_KEY=no"
    set "GOOGLE_DEFAULT_CLIENT_ID=no"
    set "GOOGLE_DEFAULT_CLIENT_SECRET=no"
)
if defined CHROMIUM (
    start "" "%CHROMIUM%" --app="http://127.0.0.1:%PORT%" --user-data-dir="%LOCALAPPDATA%\tgsell_desktop_profile" --log-level=3 --no-first-run --no-default-browser-check
    if defined PS start "" /b %PS% -NoProfile -ExecutionPolicy Bypass -Command "Start-Sleep -Milliseconds 800; try { (New-Object Net.WebClient).UploadString('http://127.0.0.1:%PORT%/api/v1/system/window/strip-frame', '') } catch {}" >nul 2>&1
    goto :eof
)
start "" "http://127.0.0.1:%PORT%"
goto :eof

:open_verb
REM `start.bat open`: the window of a server that is already running -- what desktop.bat asks
REM for. It never starts one: a window onto nothing is not what was asked.
call :is_running
if defined NOT_OURS goto :not_ours
if defined SERVER_UP (
    call :open_window
    exit /b 0
)
echo.
echo   Saba Center is not running on port %PORT%. Run start.bat to start it.
echo.
exit /b 1

:status_verb
call :is_running
if defined NOT_OURS goto :not_ours
echo.
if not defined SERVER_UP goto :status_down
echo   Saba Center is running: http://127.0.0.1:%PORT%
call :check_code
if "%CODE_STATE%"=="update" echo   [i] This folder holds a newer version. start.bat restarts the app to load it.
if "%CODE_STATE%"=="busy" echo   [i] This folder holds a newer version. It waits while a sell run is live.
echo.
exit /b 0

:status_down
echo   Saba Center is not running on port %PORT%.
echo.
exit /b 1

:stop_server
REM Said only once it is true. This used to print "cleanly stopped" whatever happened -- with
REM nothing running, or with the request refused -- the same promise the app's own Stop button
REM stopped making on 2026-10-19.
echo.
call :is_running
if defined NOT_OURS goto :not_ours
if not defined SERVER_UP (
    echo   [i] Saba Center is not running on port %PORT% -- nothing to stop.
    echo.
    exit /b 0
)
echo   [●] Stopping Saba Center -- the server and its background workers...
call :stop_and_wait
if "%STOP_RESULT%"=="stopped" goto :stopped
if "%STOP_RESULT%"=="refused" (
    echo   [X] The server did not take the stop request. Press Ctrl+C in its own window,
    echo       or use the close button inside the app.
    echo.
    exit /b 1
)
echo   [!] Asked to stop, and still answering after 20 seconds. Close its window.
echo.
exit /b 1

:stopped
echo   [✓] Saba Center has stopped.
REM TG Lab's Telegram windows are not the server's to close. With their bridges gone they cannot
REM connect at all -- they never dial direct -- so say so, rather than leave a window that sits
REM at "Connecting..." looking like a fault.
echo   [i] Telegram windows opened from TG Lab stay open. They cannot connect until
echo       Saba Center runs again -- they go out only through its exit bridges.
echo.
exit /b 0

:usage
echo.
echo   start.bat            start Saba Center -- or open its window if it is running,
echo                        restarting it first when this folder holds a newer version.
echo                        On a machine that lacks them it downloads, checks and installs
echo                        Python and Node by itself, then the packages, the interface and
echo                        TG Lab's tools. Nothing is asked, and no settings file is read.
echo                        It starts as Administrator: Windows asks once, and No starts it
echo                        with standard rights. To stop being asked, switch it off in the
echo                        app: Settings, Site Settings, Start with Administrator rights.
echo   start.bat open       open the app window of the server that is running
echo   start.bat status     say whether it is running, and where
echo   start.bat stop       stop the server and its workers, and wait until it has
echo   start.bat restart    stop it and start it again
echo   start.bat local      start it, or start it again, with the sign-in checked on this
echo                        PC: for while the sign-in server is closed. A PC nobody has
echo                        signed in on does this by itself; it gives way to the server
echo                        as soon as that answers again.
echo   start.bat help       this list
echo.
echo   desktop.bat takes the same words. The port is 8765, or TGSELL_PORT when
echo   this window sets it. Now: %PORT%.
echo.
exit /b 0

:is_running
REM The app's own health route, else anything listening on the port -- a server still starting,
REM or one too busy to answer within curl's patience, is not a free port to start a second on.
REM NOT_OURS is set beside SERVER_UP when what listens is another program (:whose_port): every
REM caller that would act on the port goes to :not_ours first.
set "SERVER_UP="
set "NOT_OURS="
curl.exe -s -f -o nul --max-time 5 http://127.0.0.1:%PORT%/api/v1/health >nul 2>&1
if not errorlevel 1 set "SERVER_UP=1"
if defined SERVER_UP goto :eof
call :probe_port
if defined SERVER_UP call :whose_port
goto :eof

:probe_port
REM Without a working shell the health route above is the whole answer. The exit code is compared
REM as a number: a PowerShell that cannot load exits -65536, and `if not errorlevel 1` read that
REM as "the port is open" -- so this file told a machine with nothing running that the app was
REM already up, opened a window onto a dead port, and did nothing else (2026-11-09).
if not defined PS goto :eof
%PS% -NoProfile -ExecutionPolicy Bypass -Command "$tcp = New-Object Net.Sockets.TcpClient; try { $tcp.Connect('127.0.0.1', %PORT%); $tcp.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
if %errorlevel% EQU 0 set "SERVER_UP=1"
goto :eof

:whose_port
REM Something listens on the port and the app's health route did not answer. Saba Center gives
REM that route 200, or -- while it starts, or when it is too busy -- no answer at all (000). A
REM program that gives it an HTTP answer of its own, a 404 most often, is another program. Until
REM 2026-12-22 that program was taken for the app: `status` said "running", `stop` asked it to
REM stop, and a click opened the app's window onto its page. Three seconds at most, so that one
REM which never answers cannot hold the start. A program that speaks no HTTP at all is still
REM taken for the app starting: a second app on its port is what :is_running is there to prevent.
set "HEALTH_HTTP="
for /f %%H in ('curl.exe -s -o nul --max-time 3 -w "%%{http_code}" http://127.0.0.1:%PORT%/api/v1/health 2^>nul') do set "HEALTH_HTTP=%%H"
if not defined HEALTH_HTTP goto :eof
if "%HEALTH_HTTP%"=="000" goto :eof
if "%HEALTH_HTTP%"=="200" goto :eof
set "NOT_OURS=1"
goto :eof

:not_ours
REM Said, and nothing done: no window onto another program's page, and no request to it to stop.
REM A window that a click opened would close on the words, so it waits there; a word typed in a
REM command window gets its prompt back.
call :name_the_holder
echo.
echo   [!] Port %PORT% is in use by another program, not Saba Center.
if defined PORT_HOLDER for %%H in ("%PORT_HOLDER%") do echo       It is %%~H.
echo       Close that program, then run start.bat again. Or give Saba Center another
echo       port: in a command window, set TGSELL_PORT=8766 and then run start.bat.
echo.
if "%~1"=="" pause
if /i "%~1"=="admin" pause
exit /b 1

:name_the_holder
REM The program's name and process id, where a PowerShell runs to ask Windows for them. Through a
REM file, and echoed from a `for` variable: its name is never part of a line cmd.exe parses.
set "PORT_HOLDER="
if not defined PS goto :eof
set "HOLDER_FILE=%TEMP%\tgsell-port-%RANDOM%.txt"
%PS% -NoProfile -ExecutionPolicy Bypass -Command "$c = Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if ($c) { $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue; if ($p) { '{0} (process {1})' -f $p.ProcessName, $p.Id } }" > "%HOLDER_FILE%" 2>nul
if exist "%HOLDER_FILE%" for /f "usebackq delims=" %%L in ("%HOLDER_FILE%") do set "PORT_HOLDER=%%L"
del /q "%HOLDER_FILE%" >nul 2>&1
goto :eof

:stop_and_wait
REM Ask the running server to stop, then wait for its port to close. STOP_RESULT is stopped,
REM refused (the request was not taken) or timeout (still answering after 20 seconds). The
REM answer to the request arrives before the process has gone, so "stopped" is said about a
REM server that has stopped, not one that has only been asked to. `start.bat stop` and both
REM restarts use it.
set "STOP_RESULT=refused"
curl.exe -s -f -o nul --max-time 15 -X POST http://127.0.0.1:%PORT%/api/v1/system/window/stop >nul 2>&1
if errorlevel 1 goto :eof
set "STOP_RESULT=timeout"
for /l %%i in (1,1,20) do (
    call :is_running
    if not defined SERVER_UP (
        set "STOP_RESULT=stopped"
        goto :eof
    )
    call :sleep_1s
)
goto :eof

:check_code
REM CODE_STATE for the server on PORT, from GET /system/code (services\code_freshness.py):
REM current -- open its window; update -- this folder holds newer code, restart it; busy --
REM newer code while a sell run is live, ask first; unknown -- no clear answer, open its window
REM as before. A 404 from a server whose health route answers is a Saba Center older than the
REM question, and so older than this file: update. The three words cannot be found inside
REM one another, so findstr cannot mistake one for another.
set "CODE_STATE=unknown"
set "CODE_HTTP="
set "CODE_BODY=%TEMP%\tgsell-code-%RANDOM%.txt"
curl.exe -s --max-time 10 -o "%CODE_BODY%" -w "%%{http_code}" http://127.0.0.1:%PORT%/api/v1/system/code > "%CODE_BODY%.status" 2>nul
if exist "%CODE_BODY%.status" for /f "usebackq delims=" %%S in ("%CODE_BODY%.status") do set "CODE_HTTP=%%S"
if "%CODE_HTTP%"=="404" curl.exe -s -f -o nul --max-time 10 http://127.0.0.1:%PORT%/api/v1/health >nul 2>&1 && set "CODE_STATE=update"
if "%CODE_HTTP%"=="200" findstr /c:"up_to_date" "%CODE_BODY%" >nul 2>&1 && set "CODE_STATE=current"
if "%CODE_HTTP%"=="200" findstr /c:"update_ready" "%CODE_BODY%" >nul 2>&1 && set "CODE_STATE=update"
if "%CODE_HTTP%"=="200" findstr /c:"update_busy" "%CODE_BODY%" >nul 2>&1 && set "CODE_STATE=busy"
del /q "%CODE_BODY%" "%CODE_BODY%.status" >nul 2>&1
goto :eof

:find_powershell
REM PS is the PowerShell every call below uses: pwsh (PowerShell 7) if it runs, else powershell
REM (Windows PowerShell 5.1) if it runs, else nothing -- and each caller says what it cannot do
REM without one. Proved by running it, with the exit code read as a number, because a 5.1 that
REM fails to load still exists on PATH and exits -65536.
set "PS="
pwsh -NoProfile -ExecutionPolicy Bypass -Command "exit 0" >nul 2>&1
if %errorlevel% EQU 0 set "PS=pwsh"
if defined PS goto :eof
powershell -NoProfile -ExecutionPolicy Bypass -Command "exit 0" >nul 2>&1
if %errorlevel% EQU 0 set "PS=powershell"
if defined PS goto :eof
echo   [!] Neither PowerShell 7 ^(pwsh^) nor Windows PowerShell runs on this machine. The app
echo       still starts; the Administrator prompt, the port probe and the signature check on
echo       a downloaded installer need one. https://aka.ms/powershell installs PowerShell 7.
echo.
goto :eof

:resolve_port
set "PORT=8765"
if defined TGSELL_PORT (
    set "PORT=%TGSELL_PORT%"
    goto :eof
)
goto :eof

:run_as_admin
REM Asked on 2026-10-21: "when the user clicks start.bat it opens directly in full access mode".
REM Until then Administrator was a second step -- sign in, Account, Device Access, Restart as
REM Administrator -- and every admin capability read "not in effect" until someone found it. The
REM rights are Windows' to give, so this asks Windows: its own UAC prompt, the operator answers
REM Yes, and start.bat starts again elevated in a window of its own. Nothing goes around the
REM prompt. No -- or TGSELL_RUN_AS_ADMIN=false -- starts with standard rights exactly as before,
REM and Restart as Administrator is still in Device Access.
call :is_admin
if defined IS_ADMIN goto :eof
call :resolve_run_as_admin
for %%V in (false 0 no off) do if /i "%RUN_AS_ADMIN%"=="%%V" goto :eof

echo.
echo   [●] Asking Windows for Administrator rights -- Saba Center's full access mode.
echo       Answer Yes on the Windows prompt; it names Windows Command Processor.
echo.
REM The new window's environment is fresh: this one's TGSELL_ settings travel as NAME=value lines
REM in a file it reads, never runs, and deletes. The token is digits, so its name needs no quoting.
set "ENV_TOKEN=%RANDOM%%RANDOM%"
set TGSELL_ > "%TEMP%\tgsell-env-%ENV_TOKEN%.txt" 2>nul
REM cmd /c strips one outer pair of quotes, which keeps the pair around a path with spaces.
set "ELEVATE_ARGS=/c ""%~f0" admin %ENV_TOKEN%""
if not defined PS goto :run_as_admin_refused
%PS% -NoProfile -ExecutionPolicy Bypass -Command "try { Start-Process -FilePath (Join-Path $env:SystemRoot 'System32\cmd.exe') -ArgumentList $env:ELEVATE_ARGS -Verb RunAs -ErrorAction Stop; exit 0 } catch { exit 1 }" >nul 2>&1
if %errorlevel% NEQ 0 goto :run_as_admin_refused
set "HANDED_TO_ADMIN=1"
echo   [✓] Continuing in the Administrator window.
echo.
goto :eof

:run_as_admin_refused
del /q "%TEMP%\tgsell-env-%ENV_TOKEN%.txt" >nul 2>&1
echo   [!] Administrator rights were not given -- starting with standard rights.
echo       Account, Device Access, Restart as Administrator asks again from the app.
echo.
goto :eof

:take_forwarded_env
REM %1 is :run_as_admin's token. Digits only, so the file read is always one of its own. Lines are
REM NAME=value as `set` wrote them; the launcher's two markers stay behind, so this window sizes
REM itself and shows the banner.
if "%~1"=="" goto :eof
for /f "delims=0123456789" %%X in ("%~1") do goto :eof
set "ENV_FILE=%TEMP%\tgsell-env-%~1.txt"
if not exist "%ENV_FILE%" goto :eof
for /f "usebackq tokens=1,* delims==" %%A in ("%ENV_FILE%") do if /i not "%%A"=="TGSELL_WINDOW_CONFIGURED" if /i not "%%A"=="TGSELL_BANNER_SHOWN" set "%%A=%%B"
del /q "%ENV_FILE%" >nul 2>&1
goto :eof

:is_admin
REM Elevated means the token's integrity is High (S-1-16-12288), or System above it. Membership of
REM Administrators is not it: an administrator's everyday token lists that group "for deny only".
REM Full paths: a Git or MSYS whoami earlier on PATH answers /groups with "extra operand".
set "IS_ADMIN="
"%SystemRoot%\System32\whoami.exe" /groups 2>nul | "%SystemRoot%\System32\findstr.exe" /c:"S-1-16-12288" /c:"S-1-16-16384" >nul 2>&1
if not errorlevel 1 set "IS_ADMIN=1"
goto :eof

:resolve_run_as_admin
REM This window's word, else what was chosen in the app (Settings, Site Settings, Start with
REM Administrator rights), else on. The choice is a row in the app's database and the app is not
REM running yet to be asked, so preflight reads it: standard library only, read-only, and silent
REM when there is no database, no such row, or -- on the first click -- no virtualenv to run it.
REM Its answer comes through a file of NAME=value lines, the way :take_forwarded_env reads one.
set "RUN_AS_ADMIN=true"
if defined TGSELL_RUN_AS_ADMIN (
    set "RUN_AS_ADMIN=%TGSELL_RUN_AS_ADMIN%"
    goto :eof
)
if not exist ".venv\Scripts\python.exe" goto :eof
set "CHOICES=%TEMP%\tgsell-choices-%RANDOM%.txt"
.venv\Scripts\python.exe -m app.server.preflight launcher > "%CHOICES%" 2>nul
if exist "%CHOICES%" for /f "usebackq tokens=1,* delims==" %%A in ("%CHOICES%") do if /i "%%A"=="RUN_AS_ADMIN" set "RUN_AS_ADMIN=%%~B"
del /q "%CHOICES%" >nul 2>&1
goto :eof

:resolve_auto_install
REM :resolve_port's rule again: this window, else on. On, a machine with no Python or no Node
REM gets them without a question -- the click on start.bat is the answer. Off asks before each
REM download, which is what this file did until 2026-11-03; it is a word for this window, said
REM before the click, because on the machine it matters to there is no app yet to choose it in.
set "AUTO_INSTALL=true"
if defined TGSELL_AUTO_INSTALL (
    set "AUTO_INSTALL=%TGSELL_AUTO_INSTALL%"
    goto :eof
)
goto :eof

:resolve_local_mode
REM Where people sign in on this start (D261), handed to `serve --local`, which decides:
REM   when-closed  the default. The sign-in server is asked whether it answers. If not, and
REM                nobody on this PC was ever vouched for by it -- a new PC, or one set up in
REM                local mode -- this PC checks the sign-in itself. Where the server has vouched
REM                for somebody, its seven offline days stand, and the app says so.
REM   always       `start.bat local`: the same on any PC, whoever is on it, until the server
REM                answers again.
REM   never        TGSELL_LOCAL_MODE=never, set in this window: the sign-in server or nobody.
REM This window's word, else the default -- :resolve_port's rule. Any other word is the default.
set "LOCAL_MODE=when-closed"
if not defined TGSELL_LOCAL_MODE goto :eof
for %%V in (always never) do if /i "%TGSELL_LOCAL_MODE%"=="%%V" set "LOCAL_MODE=%%V"
goto :eof

:ask_to_continue
REM Nothing is asked unless TGSELL_AUTO_INSTALL is off. Off, the question is the one this file
REM always asked: Enter goes on, C stops this download and the caller says how to do it by hand.
set "INSTALL_DECLINED="
for %%V in (false 0 no off) do if /i "%AUTO_INSTALL%"=="%%V" goto :ask_to_continue_prompt
goto :eof

:ask_to_continue_prompt
set "REPLY="
set /p "REPLY=      Press Enter to continue, or C to cancel: "
if /i "%REPLY%"=="C" set "INSTALL_DECLINED=1"
echo.
goto :eof

:sleep_1s
REM One second that needs no console: `timeout` refuses to run when input is redirected, which
REM is how a launcher is run from another program, and then waits for nothing at all.
ping -n 2 127.0.0.1 >nul 2>&1
goto :eof



REM =========================================================================================
REM   Finding Python
REM =========================================================================================

:take_venv
REM The Python of the environment an earlier start made, asked what every other one is asked
REM (:try_python): does it run, and is it 3.12 to 3.14? Half a second. One that no longer runs
REM -- its Python was removed -- or is out of range leaves PYTHON unset, and the PC is searched
REM as on a first start.
if exist ".venv\Scripts\python.exe" call :try_python .venv\Scripts\python.exe
goto :eof


:find_python
REM (1) PATH first, because a machine that was set up with the box ticked answers here and none
REM     of the rest runs. `py -3.12` leads: on a machine with several versions the launcher can
REM     name the one the pins were chosen against, which no bare name can.
for %%C in ("py -3.12" "python" "py -3" "py" "python3") do if not defined PYTHON call :try_python %%~C
if defined PYTHON goto :eof

REM (2) The launcher itself, at the two places its installers put it. A machine can have the
REM     launcher without `python` on PATH -- and without `py` on PATH either, because the
REM     per-user launcher folder is added by the same checkbox nobody ticks.
for %%L in ("%LOCALAPPDATA%\Programs\Python\Launcher\py.exe" "%WINDIR%\py.exe") do if not defined PYTHON if exist "%%~L" call :try_launcher "%%~fL"
if defined PYTHON goto :eof

REM (3) The registry. Every python.org installer writes ExecutablePath under PythonCore, in
REM     HKCU for a per-user install and HKLM for a per-machine one. This is the authoritative
REM     answer to "what Python is on this machine", and it is true whatever PATH says.
call :try_registry "HKCU\Software\Python\PythonCore"
if not defined PYTHON call :try_registry "HKLM\Software\Python\PythonCore"
if not defined PYTHON call :try_registry "HKLM\Software\WOW6432Node\Python\PythonCore"
if defined PYTHON goto :eof

REM (4) And the folders, for an install whose registry entry was written under another account,
REM     or removed, or never made at all: the Python install manager, uv, conda, and a plain
REM     C:\Python312 from an installer run long enough ago.
call :try_dir "%LOCALAPPDATA%\Programs\Python\Python3*"
if not defined PYTHON call :try_dir "%ProgramFiles%\Python3*"
if not defined PYTHON call :try_dir "%PF86%\Python3*"
if not defined PYTHON call :try_dir "%SystemDrive%\Python3*"
if not defined PYTHON call :try_dir "%LOCALAPPDATA%\Python\pythoncore-3.*"
if not defined PYTHON call :try_dir "%APPDATA%\uv\python\cpython-3.*"
if not defined PYTHON call :try_dir "%USERPROFILE%\miniconda3"
if not defined PYTHON call :try_dir "%USERPROFILE%\anaconda3"
if not defined PYTHON call :try_dir "%ProgramData%\miniconda3"
if not defined PYTHON call :try_dir "%ProgramData%\anaconda3"
goto :eof


:try_launcher
REM %1 is a py.exe. Ask it for 3.12 before letting it choose, for the same reason as above.
call :try_python "%~1" -3.12
if not defined PYTHON call :try_python "%~1" -3
goto :eof


:try_registry
REM %1 is a PythonCore key. `reg query /s` walks every version under it; the value lands in the
REM tail of the line, so tokens=2,* keeps a path with spaces in it in one piece.
for /f "tokens=2,*" %%A in ('reg query "%~1" /s /v ExecutablePath 2^>nul ^| findstr /i /c:"ExecutablePath"') do if not defined PYTHON if exist "%%~B" call :try_python "%%~B"
goto :eof


:try_dir
REM %1 is a folder, or a wildcard over folders. Sorted ascending by name, so where a machine has
REM several the oldest that is still new enough wins -- which is the one with the most wheels.
for /d %%D in ("%~1") do if not defined PYTHON if exist "%%~fD\python.exe" call :try_python "%%~fD\python.exe"
goto :eof


:try_python
REM %* is a command line that should be a Python: a bare name from PATH, a quoted absolute path,
REM or the launcher with a version flag. It is accepted only if it genuinely runs Python and is
REM new enough.
set "_ver="
set "_name="
%* -c "import sys;print(sys.version_info[0]*100+sys.version_info[1])" > "%PROBE%" 2>nul
if %errorlevel% NEQ 0 goto :try_python_done
for /f "usebackq tokens=1" %%A in ("%PROBE%") do set "_ver=%%A"
if not defined _ver goto :try_python_done

REM A bare number is the only answer that means anything. The Store stub writes its
REM advertisement to stderr, which is redirected away, but a banner on stdout would arrive here
REM looking like a version -- so anything carrying a non-digit is discarded, not compared.
for /f "delims=0123456789" %%X in ("%_ver%") do set "_ver="
if not defined _ver goto :try_python_done

%* -c "import sys;print(sys.version.split()[0])" > "%PROBE%" 2>nul
for /f "usebackq tokens=1" %%A in ("%PROBE%") do set "_name=%%A"

REM Remember the first working Python even when it is not usable, so the refusal can name it.
if not defined PYSEEN set "PYSEEN=%_name%"

REM 3.12 to 3.14 only -- the versions CI verifies. A newer one (3.15 at the time of writing) is
REM passed over, not taken: packages such as PyYAML have no ready-made wheel for it yet, so pip
REM tries to compile them and stops at "Microsoft Visual C++ 14.0 or greater is required". When
REM nothing in range is found, :offer_python fetches 3.12 to sit beside the newer one.
if %_ver% GEQ 312 if %_ver% LEQ 314 (
    set "PYTHON=%*"
    set "PYVER=%_ver%"
    set "PYNAME=%_name%"
)

:try_python_done
del /q "%PROBE%" >nul 2>&1
goto :eof


REM =========================================================================================
REM   Finding Node
REM =========================================================================================

:find_node
call :try_node node
if defined NODE goto :eof

REM The installers, the version managers, and the copy this script may have unpacked itself.
REM One call per folder rather than a `for` over a parenthesised list spanning several lines:
REM the list form works, but every guard in it has to be written on the single `do` line, and
REM the folder that is only a folder on a machine with that one version manager then needs its
REM emptiness checked there too. Here each candidate is one line and :take_node owns the guards.
call :take_node "%ProgramFiles%\nodejs"
if not defined NODE call :take_node "%PF86%\nodejs"
if not defined NODE call :take_node "%LOCALAPPDATA%\Programs\nodejs"
if not defined NODE call :take_node "%LOCALAPPDATA%\Volta\bin"
if not defined NODE call :take_node "%NVM_SYMLINK%"
if not defined NODE call :take_node "%CD%\.tools\node"
if defined NODE goto :eof

REM nvm-windows keeps every version in a folder of its own and only symlinks the active one.
for /d %%D in ("%APPDATA%\nvm\v*") do if not defined NODE call :take_node "%%~fD"
goto :eof


:take_node
REM %1 is a folder that may hold node.exe -- it can as easily be empty, because the variable it
REM was built from is only set on a machine that has that particular version manager. npm is
REM npm.cmd beside node.exe in every one of these layouts, so putting the folder on PATH is
REM what makes :engine's `npm ci` and `npm run build` work.
if "%~1"=="" goto :eof
if not exist "%~1\node.exe" goto :eof
call :try_node "%~1\node.exe"
if not defined NODE goto :eof
set "PATH=%~1;%PATH%"
goto :eof


:try_node
set "_nv="
%* --version > "%PROBE%" 2>nul
if %errorlevel% NEQ 0 goto :try_node_done
for /f "usebackq tokens=1" %%A in ("%PROBE%") do set "_nv=%%A"
if not defined _nv goto :try_node_done

REM Node answers `v22.20.0`. The leading v is the shape that says this was Node, and not a shim
REM that printed something friendly on its way to doing nothing.
if /i not "%_nv:~0,1%"=="v" goto :try_node_done

REM And new enough: the interface is built by Vite 8, which runs on Node 20.19+ or 22.12+ and on
REM nothing older (its own engines field). A Node below that is remembered so the message can
REM name it, and is not taken -- the portable one this file fetches is 22.20.0.
set "_major="
set "_minor="
for /f "tokens=1,2 delims=." %%A in ("%_nv:~1%") do (
    set "_major=%%A"
    set "_minor=%%B"
)
for /f "delims=0123456789" %%X in ("%_major%%_minor%") do set "_major="
if not defined _major goto :try_node_done
if not defined _minor set "_minor=0"
set "_node_ok="
if %_major% GEQ 23 set "_node_ok=1"
if %_major% EQU 22 if %_minor% GEQ 12 set "_node_ok=1"
if %_major% EQU 20 if %_minor% GEQ 19 set "_node_ok=1"
if not defined _node_ok (
    if not defined NODESEEN set "NODESEEN=%_nv%"
    goto :try_node_done
)
set "NODE=%*"
set "NODEVER=%_nv%"

:try_node_done
del /q "%PROBE%" >nul 2>&1
goto :eof


REM =========================================================================================
REM   Fetching what is genuinely absent
REM =========================================================================================

:offer_python
if defined PYSEEN goto :offer_python_old
echo   [!] Python was not found on this machine.
echo.
echo       PATH, the registry, and every folder the installers use were all looked
echo       in. There is no Python here.
goto :offer_python_ask

:offer_python_old
echo   [!] Python %PYSEEN% is installed here, and this app needs Python 3.12 to 3.14.
echo.
echo       Installing 3.12 does not remove the version already here. The two live
echo       side by side, and this script picks the one it can use.

:offer_python_ask
echo.
echo       Python %PY_VERSION% is downloaded from python.org now -- about 26 MB -- and
echo       installed for your user only: no administrator rights, nothing outside
echo       your own account changes, and "Add python.exe to PATH" -- the box the
echo       installer leaves clear and almost nobody notices -- is ticked for you.
echo       The installer is checked for the Python Software Foundation's own
echo       signature before it runs. Nothing to click: its progress window is the
echo       installer's own, and this window carries on when it has finished.
echo.
call :ask_to_continue
if defined INSTALL_DECLINED goto :eof
echo   [●] Downloading Python %PY_VERSION%...
set "PY_SETUP=%TEMP%\python-%PY_VERSION%-%PY_ARCH%.exe"
call :download "https://www.python.org/ftp/python/%PY_VERSION%/python-%PY_VERSION%-%PY_ARCH%.exe" "%PY_SETUP%"
if not exist "%PY_SETUP%" goto :download_failed
call :verify_signature "%PY_SETUP%" "Python Software Foundation"
if not defined SIGNATURE_OK goto :unverified_download
echo.
echo   [●] Installing Python %PY_VERSION%. The progress window that appears is the installer's own.
REM InstallAllUsers=0 and InstallLauncherAllUsers=0 are together what keep this out of UAC:
REM both halves go under the user's profile, and nothing needs elevation. PrependPath=1 is the
REM box nobody ticks, ticked.
"%PY_SETUP%" /passive InstallAllUsers=0 InstallLauncherAllUsers=0 PrependPath=1 Include_test=0
del /q "%PY_SETUP%" >nul 2>&1
echo.
REM PrependPath edits the registry, and this window's copy of PATH was taken before that
REM happened -- so nothing on PATH has changed here and looking there again would prove nothing.
REM The search below finds the new install by its registry key and its folder, which is where it
REM certainly is.
set "PYSEEN="
call :find_python
goto :eof


:offer_node
if defined NODESEEN (
    echo   [!] Node %NODESEEN% is installed here, and the interface build ^(Vite 8^) needs
    echo       Node 20.19 or newer, or 22.12 or newer. Nothing on the machine changes: a
    echo       portable copy is unpacked beside it, inside this folder.
) else (
    echo   [!] Node.js was not found, and the interface has never been built here.
)
echo.
echo       The interface is built from source the first time this runs, and that
echo       needs Node. Without it the app starts with no screens at all -- only
echo       the API reference at http://127.0.0.1:%PORT%/api/docs. The Imports
echo       upload and note workflow is available after this UI build completes.
echo.
echo       Node %NODE_VERSION% is downloaded from nodejs.org now -- about 34 MB. This one
echo       is not an installer: it unpacks into .tools\node inside this folder, so
echo       nothing is installed on the machine and deleting this project removes
echo       every trace. The archive is checked against the SHASUMS256.txt nodejs.org
echo       publishes beside it before it is unpacked.
echo.
call :ask_to_continue
if defined INSTALL_DECLINED goto :eof
echo   [●] Downloading Node %NODE_VERSION%...
set "NODE_ZIP=%TEMP%\node-%NODE_VERSION%-win-%NODE_ARCH%.zip"
set "NODE_SUMS=%TEMP%\node-%NODE_VERSION%-SHASUMS256.txt"
call :download "https://nodejs.org/dist/%NODE_VERSION%/node-%NODE_VERSION%-win-%NODE_ARCH%.zip" "%NODE_ZIP%"
if not exist "%NODE_ZIP%" goto :download_failed
call :download "https://nodejs.org/dist/%NODE_VERSION%/SHASUMS256.txt" "%NODE_SUMS%"
if not exist "%NODE_SUMS%" goto :download_failed
call :verify_sha256 "%NODE_ZIP%" "%NODE_SUMS%" "node-%NODE_VERSION%-win-%NODE_ARCH%.zip"
del /q "%NODE_SUMS%" >nul 2>&1
if not defined DIGEST_OK goto :unverified_node
echo.
echo   [●] Unpacking Node into .tools\node...
if not exist ".tools" mkdir ".tools"
if exist ".tools\node" rd /s /q ".tools\node"
call :unpack_node
if exist ".tools\node-%NODE_VERSION%-win-%NODE_ARCH%" ren ".tools\node-%NODE_VERSION%-win-%NODE_ARCH%" "node"
del /q "%NODE_ZIP%" >nul 2>&1
echo.
call :find_node
goto :eof


:unpack_node
REM tar has shipped in Windows since 1803 and reads zip perfectly well. Expand-Archive is the
REM fallback for anything older, and is slower rather than worse.
if exist "%SystemRoot%\System32\tar.exe" (
    "%SystemRoot%\System32\tar.exe" -xf "%NODE_ZIP%" -C ".tools"
    goto :eof
)
if defined PS (
    %PS% -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath $env:NODE_ZIP -DestinationPath '.tools' -Force"
    goto :eof
)
echo   [X] Neither tar.exe nor a working PowerShell is here to unpack the archive.
goto :eof


:download
REM %1 url, %2 destination, both already quoted. curl has shipped in Windows since 1803; the
REM PowerShell fallback is for anything older, where it is the one thing certainly present.
if exist "%SystemRoot%\System32\curl.exe" (
    "%SystemRoot%\System32\curl.exe" -L --fail --retry 2 --retry-delay 2 -# -o %2 %1
    goto :eof
)
set "DL_URL=%~1"
set "DL_OUT=%~2"
if not defined PS (
    echo   [X] Neither curl.exe nor a working PowerShell is here to download with.
    goto :eof
)
%PS% -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri $env:DL_URL -OutFile $env:DL_OUT"
goto :eof


:download_failed
echo.
echo   [X] The download did not finish. Usually no internet connection, or a proxy
echo       or a firewall in the way.
echo.
goto :eof


:verify_signature
REM %1 a downloaded executable, %2 the publisher its certificate must name. Windows' own check
REM of the Authenticode signature, and the signer must be the maker -- the rule tools_setup.py
REM applies to every executable it fetches, applied here to the one this file fetches. An
REM unattended installer is the one download that must never run unchecked: a proxy or a captive
REM portal that rewrites downloads would otherwise be handed a run as this user.
set "SIGNATURE_OK="
set "SIG_FILE=%~1"
set "SIG_PUBLISHER=%~2"
REM Windows checks Authenticode only through PowerShell; with none that runs, the check cannot
REM pass -- and an installer that cannot be checked is not run. Read as a number: a shell that
REM crashed used to count as a valid signature here.
if not defined PS (
    echo   [!] No PowerShell runs on this machine, so the installer's signature cannot be checked.
    goto :eof
)
%PS% -NoProfile -ExecutionPolicy Bypass -Command "$s = Get-AuthenticodeSignature -LiteralPath $env:SIG_FILE; if ($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -like ('*' + $env:SIG_PUBLISHER + '*')) { exit 0 } else { exit 1 }" >nul 2>&1
if %errorlevel% EQU 0 set "SIGNATURE_OK=1"
goto :eof


:verify_sha256
REM %1 a downloaded archive, %2 the SHASUMS256.txt its maker publishes beside it, %3 the name to
REM look up in that list. nodejs.org signs nothing inside a zip, so the digest it publishes is
REM the check; the list is fetched over HTTPS from the same place as the archive.
set "DIGEST_OK="
set "DG_FILE=%~1"
set "DG_SUMS=%~2"
set "DG_NAME=%~3"
REM certutil ships with every Windows and needs no PowerShell: the published line whose second
REM token is exactly the file's name, against the digest certutil prints (older builds space the
REM bytes out; the spaces go). The PowerShell line is the fallback for a machine without it.
set "DG_WANT="
set "DG_HAVE="
for /f "usebackq tokens=1,2" %%A in ("%DG_SUMS%") do if /i "%%B"=="%DG_NAME%" if not defined DG_WANT set "DG_WANT=%%A"
if exist "%SystemRoot%\System32\certutil.exe" (
    REM The command string must not begin with a quote -- cmd strips the outer pair and breaks
    REM the line -- so the two executables go unquoted; %SystemRoot% carries no space.
    for /f "skip=1 tokens=*" %%H in ('%SystemRoot%\System32\certutil.exe -hashfile "%DG_FILE%" SHA256 ^| %SystemRoot%\System32\findstr.exe /v /i /c:"CertUtil"') do if not defined DG_HAVE set "DG_HAVE=%%H"
)
if defined DG_HAVE set "DG_HAVE=%DG_HAVE: =%"
if defined DG_WANT if defined DG_HAVE (
    if /i "%DG_WANT%"=="%DG_HAVE%" set "DIGEST_OK=1"
    goto :eof
)
if not defined PS goto :eof
%PS% -NoProfile -ExecutionPolicy Bypass -Command "$line = Select-String -LiteralPath $env:DG_SUMS -Pattern ('\s' + [regex]::Escape($env:DG_NAME) + '$') | Select-Object -First 1; if (-not $line) { exit 1 }; $want = ($line.Line -split '\s+')[0].ToLower(); $have = (Get-FileHash -LiteralPath $env:DG_FILE -Algorithm SHA256).Hash.ToLower(); if ($want -eq $have) { exit 0 } else { exit 1 }" >nul 2>&1
if %errorlevel% EQU 0 set "DIGEST_OK=1"
goto :eof


:unverified_download
echo.
echo   [X] The download does not carry its maker's signature -- or no PowerShell runs here
echo       to check it -- so it was not run and has been deleted. A proxy or a captive
echo       portal that rewrites downloads does this; so does a download cut short. Try
echo       again on another connection, or install by hand from the address below.
echo.
del /q "%SIG_FILE%" >nul 2>&1
goto :eof


:unverified_node
echo.
echo   [X] The Node archive does not match the checksum nodejs.org publishes for it, so
echo       it was not unpacked and has been deleted. A proxy or a captive portal that
echo       rewrites downloads does this; so does a download cut short. Try again on
echo       another connection, or install Node by hand from the address below.
echo.
del /q "%NODE_ZIP%" >nul 2>&1
goto :eof


REM =========================================================================================
REM   The ways this can stop
REM =========================================================================================

:no_python
if defined PYSEEN goto :python_too_old
echo.
echo   [X] Python is not installed.
echo.
echo       If Windows offers you the Microsoft Store, close it. Install from
echo       python.org instead -- the Store build is sandboxed and cannot reliably
echo       create the virtual environment this app needs.
goto :python_help

:python_too_old
echo.
echo   [X] Python %PYSEEN% is installed, and this app needs Python 3.12 to 3.14.
echo.
echo       Installing 3.12 does not remove the version already here; the two live
echo       side by side and this script will pick the one it can use.

:python_help
echo.
echo       Download Python 3.12:  https://www.python.org/downloads/
echo.
echo       Ticking "Add python.exe to PATH" on the first screen is no longer
echo       required -- this script looks in the install folder and the registry as
echo       well -- but it is still worth ticking for everything else.
echo.
echo       Then close this window, open the folder again, and run start.bat.
echo.
pause
exit /b 1


:no_node
echo.
if defined NODESEEN (
    echo   [X] Node %NODESEEN% is installed, and the interface build needs 20.19+ or 22.12+.
) else (
    echo   [X] Node.js is not installed, and the interface has never been built here.
)
echo.
echo       Download Node.js LTS:  https://nodejs.org
echo       The default options are correct; nothing needs changing in that installer.
echo.
echo       Then close this window, open the folder again, and run start.bat.
echo.
pause
exit /b 1


:venv_failed
echo.
echo   [X] The virtual environment could not be created.
echo.
echo       Python %PYNAME% runs, so this is usually one of:
echo         - the folder is still inside the .zip. Extract it first, to a real folder
echo           such as C:\TG_Sell, and run start.bat from there.
echo         - antivirus is blocking writes into this folder.
echo         - the disk is full, or the folder is read-only.
echo.
pause
exit /b 1


:pip_failed
echo.
echo   [X] The Python packages could not be installed.
echo.
echo       Usually no internet connection, or a package with no ready-made build for
echo       Python %PYNAME%. If the errors above mention a compiler or "Microsoft Visual
echo       C++", installing Python 3.12 from python.org and running this again is a
echo       quicker fix than installing build tools.
echo.
echo       Nothing is broken by this: sort it out, run start.bat again, and it will
echo       carry on from here.
echo.
pause
exit /b 1

