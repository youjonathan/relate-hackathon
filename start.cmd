@echo off
rem From a finished setup to the kit running for you and your AI helpers. Run it in your project's folder: it does not cd (docs/start.md).
setlocal
set "REPO=%~dp0"
if exist "%REPO%.venv\Scripts\python.exe" goto :ok
echo start stopped: no .venv in %REPO%; run setup.cmd there first. 1>&2
exit /b 1
:ok
set "PYTHONPATH=%REPO%src"
set "DO_NOT_TRACK=1"
"%REPO%.venv\Scripts\python.exe" -m gatekeeper.start %*
exit /b %ERRORLEVEL%
