@echo off
rem Stand-in for python.org's installer: always exits 5, and (like the real one) writes the log file it is given.
echo %* >>"%LOCALAPPDATA%\installer-calls.txt"
echo %* | find "/log" >nul
if not errorlevel 1 echo installer log stand-in>"%TEMP%\python-install.log"
exit /b 5
