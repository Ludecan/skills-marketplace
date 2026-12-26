@echo off
rem `codemap` for Windows (cmd and PowerShell). Run it from the root of the repo.
set "ENGINE=%~dp0..\skills\codemap\assets\codemap.py"
where py >nul 2>nul
if %errorlevel%==0 goto usepy
where python >nul 2>nul
if %errorlevel%==0 goto usepython
echo codemap: Python 3 was not found (tried py and python). Install Python 3 and run codemap again. 1>&2
exit /b 127
:usepy
py -3 "%ENGINE%" %*
exit /b %errorlevel%
:usepython
python "%ENGINE%" %*
exit /b %errorlevel%
