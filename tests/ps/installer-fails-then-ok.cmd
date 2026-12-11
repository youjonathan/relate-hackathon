@echo off
rem Stand-in for python.org's installer: exits 3 when run without /log, and succeeds (dropping the fake python.exe) on the retry that has /log.
echo %* >>"%LOCALAPPDATA%\installer-calls.txt"
echo %* | find "/log" >nul
if errorlevel 1 exit /b 3
mkdir "%LOCALAPPDATA%\Programs\Python\Python312" 2>nul
copy /y "%FAKE_PYTHON%" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" >nul
exit /b 0
