@echo off
rem From a project with a kit to a night of AI helpers working its team plan: all-nighter.cmd start --parts ... --until 08:00 --cap 6. Run it in your project's folder (docs/overnight.md).
setlocal
set "REPO=%~dp0"
if exist "%REPO%.venv\Scripts\python.exe" goto :ok
echo all-nighter stopped: no .venv in %REPO%; run setup.cmd there first. 1>&2
exit /b 1
:ok
set "PYTHONPATH=%REPO%src"
set "PYTHONSAFEPATH=1"
set "DO_NOT_TRACK=1"
"%REPO%.venv\Scripts\python.exe" -P -m gatekeeper.overnight %*
exit /b %ERRORLEVEL%
