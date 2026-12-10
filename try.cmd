@echo off
rem Play the saved example session into a fresh temporary copy and print who a signed change stops, warns and leaves alone.
setlocal
set "REPO=%~dp0"
cd /d "%REPO%" || exit /b 1
set "PYTHONPATH=src"
set "DO_NOT_TRACK=1"
".venv\Scripts\python.exe" -m gatekeeper.trycmd %*
exit /b %ERRORLEVEL%
