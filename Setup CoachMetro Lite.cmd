@echo off
setlocal
cd /d "%~dp0" || exit /b 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0SetupLocal.ps1" -Lite
if errorlevel 1 (
 echo Setup did not finish. See the error above, then run setup again.
 pause
 exit /b 1
)
echo Lite setup complete. Use Start CoachMetro OpenAI.cmd or Start CoachMetro Text Only.cmd for a private bot match.
pause
