@echo off
setlocal
cd /d "%~dp0"
set "SKIN_EDITOR_PYTHONW=%LocalAppData%\Python\pythoncore-3.14-64\pythonw.exe"
if exist "%SKIN_EDITOR_PYTHONW%" (
    start "" "%SKIN_EDITOR_PYTHONW%" "%~dp0editor\launch.py" %*
    exit /b 0
)
where pyw >nul 2>nul
if not errorlevel 1 (
    start "" pyw -3 "%~dp0editor\launch.py" %*
    exit /b 0
)
py -3 "%~dp0editor\launch.py" %*
if errorlevel 1 (
    echo.
    echo The skin editor could not start. See editor\README.md for setup.
    pause
)
