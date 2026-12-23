@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 10
if not exist "logs\" mkdir "logs"
if not exist "logs\" exit /b 10
if not exist ".venv\Scripts\python.exe" (
    echo [%date% %time%] Missing virtual environment interpreter.>>"logs\startup.log"
    popd
    exit /b 10
)
set "CYBERGUARD_DAILY=1"
".venv\Scripts\python.exe" main.py --mode ollama --limit 10 --sync-sheets <nul
set "result=%errorlevel%"
popd
exit /b %result%
