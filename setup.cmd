@echo off
rem From a fresh clone to .venv and the relate program: finds Python 3.11 to 3.13, then runs gatekeeper.setupkit (docs/windows.md). Nothing system-wide.
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONPATH=%~dp0src"
set "DO_NOT_TRACK=1"
for %%V in (3.12 3.13 3.11) do py -%%V -c "import sys" >nul 2>nul && set "PYARG=-%%V" && goto :run
python -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] <= (3, 13) else 1)" >nul 2>nul && set "PYARG=" && goto :runpython
echo setup stopped: no Python 3.11, 3.12 or 3.13 found. Install Python 3.12 from python.org, then run setup again. 1>&2
exit /b 1
:run
py %PYARG% -P -m gatekeeper.setupkit %*
exit /b %ERRORLEVEL%
:runpython
python -P -m gatekeeper.setupkit %*
exit /b %ERRORLEVEL%
