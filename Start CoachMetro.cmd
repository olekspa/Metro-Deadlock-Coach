@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PATH=%CD%\private\tools;%PATH%"
if not exist ".venv-fast\Scripts\python.exe" (
 echo Run Setup CoachMetro.cmd first.
 pause
 exit /b 1
)
".venv-fast\Scripts\python.exe" launch_fastcoach.py %*
if errorlevel 1 pause
