@echo off
rem Starts Kiln from its Python environment, offering to run the installer if it isn't set up.
setlocal
set "KILN_DIR=%~dp0"
set "KILN_LAUNCHER=%KILN_DIR%.venv\Scripts\kiln.exe"

if exist "%KILN_LAUNCHER%" goto start
echo ERROR: Kiln's Python environment is not set up.
echo Run install.cmd once to create it.
echo.
choice /c YN /m "Run the installer now"
if errorlevel 2 goto fail
call "%KILN_DIR%install.cmd"
if not exist "%KILN_LAUNCHER%" goto fail

:start
start "" "%KILN_LAUNCHER%" %*
endlocal
exit /b 0

:fail
echo.
pause
endlocal
exit /b 1
