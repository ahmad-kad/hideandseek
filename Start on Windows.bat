@echo off
rem Double-click to play. Finds Python 3.11 or newer, or offers to install it, then runs start.py.
setlocal
title Hide X Hunt
cd /d "%~dp0"
call :find
if defined PY goto run

echo.
echo One thing to install first: Python (free).
echo.
where winget >nul 2>nul
if errorlevel 1 goto page
choice /c YN /m "Install it now"
if errorlevel 2 goto page
winget install -e --id Python.Python.3.13 --scope user
call :find
if defined PY goto run

:page
echo.
echo   1. Press a key. The download page opens.
echo   2. Click the big yellow Download button and open the file.
echo   3. Tick "Add python.exe to PATH", then click Install Now.
echo   4. Double-click "Start on Windows" again.
echo.
pause
start "" "https://www.python.org/downloads/"
exit /b 0

:run
%PY% start.py %*
set STATUS=%errorlevel%
if not "%STATUS%"=="0" (
  echo.
  echo The game stopped. The message above says why.
  pause
)
exit /b %STATUS%

:find
set PY=
for %%P in ("py -3" "python" "%LocalAppData%\Programs\Python\Python313\python.exe") do call :try %%P
exit /b 0

:try
if defined PY exit /b 0
set CANDIDATE=%~1
if exist "%~1" set CANDIDATE="%~1"
%CANDIDATE% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if not errorlevel 1 set PY=%CANDIDATE%
exit /b 0
