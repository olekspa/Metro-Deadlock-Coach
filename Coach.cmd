@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PATH=%CD%\private\tools;%PATH%"
if not exist ".venv\Scripts\python.exe" (
  echo Creating isolated Python 3.12 environment...
  py -3.12 -m venv .venv || exit /b 1
)
if /i "%~1"=="stop" goto run
if /i "%~1"=="state" goto run
if not exist ".venv\coach-requirements.ready" goto install
fc /b "requirements-coach.txt" ".venv\coach-requirements.ready" >nul 2>&1 && goto run
:install
".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,12) and sys.maxsize>2**32 else 'Use 64-bit Python 3.12 in the project .venv.')" || exit /b 1
".venv\Scripts\python.exe" -m pip install --only-binary=:all: --disable-pip-version-check -r requirements-coach.txt 1>&2 || exit /b 1
copy /y "requirements-coach.txt" ".venv\coach-requirements.ready" >nul || exit /b 1
:run
".venv\Scripts\python.exe" codex_coach.py %*
exit /b %errorlevel%
