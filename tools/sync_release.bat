@echo off
rem ===================================================================
rem  Double-click launcher for tools\sync_release.py
rem  - menu is shown immediately; after each run press any key to come
rem    back to the menu, choose [0] to quit
rem  - with args : passes them straight through, runs once, no menu
rem                e.g. sync_release.bat --check
rem  - SYNC_NO_PAUSE=1 : no prompts, default action, exit (scripts)
rem ===================================================================
setlocal
cd /d "%~dp0.."

if not "%~1"=="" (
    set "ARGS=%*"
    goto run
)

:menu
echo ===============================================
echo   Release sync  -  %CD%
echo ===============================================
echo   [1] Check only     (--check, writes nothing)
echo   [2] Sync + verify  (default)
echo   [3] Sync + adb/ binaries too
echo   [0] Exit
echo ===============================================
if defined SYNC_NO_PAUSE (
    choice /c 1230 /n /t 1 /d 2 /m "Choose 1/2/3/0 >"
) else (
    choice /c 1230 /n /m "Choose 1/2/3/0 >"
)
if errorlevel 4 goto bye
if errorlevel 3 goto withadb
if errorlevel 2 goto plain
goto checkonly

:checkonly
set "ARGS=--check"
goto run

:plain
set "ARGS="
goto run

:withadb
set "ARGS=--include-adb"
goto run

:run
set "PY=%~dp0..\.venv\Scripts\python.exe"
if not exist "%PY%" (
    where python >nul 2>nul
    if errorlevel 1 (
        echo.
        echo [ERROR] No python found: .venv\Scripts\python.exe missing
        echo         and "python" is not on PATH.
        echo.
        pause
        exit /b 1
    )
    set "PY=python"
)

echo.
"%PY%" "tools\sync_release.py" %ARGS%
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (
    echo [OK] release folder is up to date.
) else (
    echo [FAILED] something needs attention, see messages above.
)

if not "%~1"=="" goto done
if defined SYNC_NO_PAUSE goto done

echo.
echo   Press any key to return to the menu . . .
pause >nul
echo.
goto menu

:bye
echo.
echo Bye.
if not defined SYNC_NO_PAUSE pause
exit /b 0

:done
exit /b %RC%
