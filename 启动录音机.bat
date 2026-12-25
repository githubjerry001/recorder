@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo Missing .venv. Run build_exe.bat first.
    pause
    exit /b 1
)

set "PYTHONPATH=%CD%\src"
start "" ".venv\Scripts\pythonw.exe" -m recorder
exit /b 0
