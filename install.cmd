@echo off
rem Sets up Kiln: creates its Python environment in .venv, installs the programs it uses
rem when they are missing, and offers a desktop shortcut.
setlocal
set "KILN_DIR=%~dp0"
set "KILN_DIR=%KILN_DIR:~0,-1%"
set "VENV_PYTHON=%KILN_DIR%\.venv\Scripts\python.exe"
set "KILN_LAUNCHER=%KILN_DIR%\.venv\Scripts\kiln.exe"

if not exist "%KILN_LAUNCHER%" goto set_up
echo Kiln's Python environment is already set up in "%KILN_DIR%\.venv".
goto tools

:set_up

if exist "%VENV_PYTHON%" goto install_packages
call :find_python
if not defined PYTHON call :offer_python
if not defined PYTHON (
    echo.
    echo ERROR: Python 3.11 or newer is required, but it was not found.
    echo Install it from https://www.python.org/downloads/ or with:
    echo     winget install Python.Python.3.13
    echo then run this installer again.
    goto fail
)

echo Creating Kiln's Python environment in "%KILN_DIR%\.venv"...
%PYTHON% -m venv "%KILN_DIR%\.venv"
if errorlevel 1 (
    echo ERROR: Could not create the Python environment.
    goto fail
)

:install_packages
echo Installing Kiln and its dependencies. This can take a few minutes...
"%VENV_PYTHON%" -m pip install --disable-pip-version-check --quiet -e "%KILN_DIR%"
if errorlevel 1 (
    echo ERROR: Could not install Kiln's dependencies. See the messages above.
    goto fail
)
echo Kiln is installed.

:tools
"%VENV_PYTHON%" "%KILN_DIR%\packaging\install_tools.py"

:shortcut
echo.
choice /c YN /m "Create a desktop shortcut"
if errorlevel 2 goto done
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$dir = $env:KILN_DIR;" ^
    "$desktop = [Environment]::GetFolderPath('Desktop');" ^
    "$link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop 'Kiln.lnk'));" ^
    "$link.TargetPath = Join-Path $dir 'start-kiln.cmd';" ^
    "$link.WorkingDirectory = $dir;" ^
    "$link.IconLocation = (Join-Path $dir 'packaging\icons\kiln.ico') + ',0';" ^
    "$link.Description = 'Kiln video converter';" ^
    "$link.Save();" ^
    "Write-Host ('Created ' + (Join-Path $desktop 'Kiln.lnk'))"
if errorlevel 1 echo ERROR: Could not create the desktop shortcut.

:done
echo.
echo Start Kiln with start-kiln.cmd or the desktop shortcut.
endlocal
exit /b 0

:fail
endlocal
exit /b 1

:find_python
rem The "python" that Windows ships without Python only opens the Microsoft Store, so each
rem candidate must actually run and be new enough.
set "PYTHON="
for %%C in ("py -3" "python" "python3") do (
    if not defined PYTHON (
        %%~C -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PYTHON=%%~C"
    )
)
exit /b 0

:offer_python
where winget >nul 2>&1 || exit /b 0
echo.
echo Python 3.11 or newer was not found.
choice /c YN /m "Install Python 3.13 with winget"
if errorlevel 2 exit /b 0
call winget install --exact --id Python.Python.3.13 --accept-source-agreements --accept-package-agreements
rem This window's PATH doesn't show the new Python yet, so look where winget puts it.
call :find_python
if not defined PYTHON if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set PYTHON="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PYTHON if exist "%ProgramFiles%\Python313\python.exe" set PYTHON="%ProgramFiles%\Python313\python.exe"
exit /b 0
