@echo off
rem Stand-in for python.org's installer (install.ps1 RELATE_TEST_PYTHON_INSTALLER): succeeds at once. Drops the fake python.exe, notes its arguments.
echo %* >>"%LOCALAPPDATA%\installer-calls.txt"
mkdir "%LOCALAPPDATA%\Programs\Python\Python312" 2>nul
copy /y "%FAKE_PYTHON%" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" >nul
exit /b 0
