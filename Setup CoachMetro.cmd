@echo off
setlocal
cd /d "%~dp0" || exit /b 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0SetupLocal.ps1"
if errorlevel 1 (
 echo Setup did not finish. See the error above, then run setup again.
 pause
 exit /b 1
)
echo Setup complete. Use Start CoachMetro.cmd for a private bot match.
pause
