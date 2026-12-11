@echo off
rem A second machine joins the team's record (docs/join.md). Run it in your project's folder: it does not cd.
setlocal
set "REPO=%~dp0"
if exist "%REPO%.venv\Scripts\python.exe" goto :ok
echo join stopped: no .venv in %REPO%; run setup.cmd there first. 1>&2
exit /b 1
:ok
set "PYTHONPATH=%REPO%src"
set "DO_NOT_TRACK=1"
"%REPO%.venv\Scripts\python.exe" -m gatekeeper.join %*
exit /b %ERRORLEVEL%
