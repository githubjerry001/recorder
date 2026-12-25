@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "NO_PAUSE="
if /I "%~1"=="--no-pause" set "NO_PAUSE=1"

set "VENV=.venv"
set "PY=%VENV%\Scripts\python.exe"
set "DIST_EXE=dist\Recorder.exe"

echo ============================================================
echo  Recorder - build a single runnable Recorder.exe
echo ============================================================
echo.

if exist "%PY%" goto :have_venv

echo [1/3] Creating the Python 3.12 virtual environment...
where py >nul 2>nul
if not errorlevel 1 py -3.12 -m venv "%VENV%"
if exist "%PY%" goto :have_venv
python -m venv "%VENV%"
if not exist "%PY%" (
    echo.
    echo ERROR: Could not create .venv.
    echo Install 64-bit Python 3.12 and make "py -3.12" or python.exe available on PATH.
    goto :fail
)

:have_venv
"%PY%" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)"
if errorlevel 1 (
    echo.
    echo ERROR: .venv is not Python 3.12. Delete the .venv folder and run this script again.
    goto :fail
)

echo [2/3] Checking build dependencies...
"%PY%" -c "import PyInstaller, PySide6, sounddevice, faster_whisper, ctranslate2, imageio_ffmpeg" >nul 2>nul
if not errorlevel 1 goto :deps_ready

echo       Installing project dependencies and PyInstaller...
where uv >nul 2>nul
if errorlevel 1 goto :install_with_pip
echo       Trying uv (fast; reuses its local cache when available)...
set "UV_HTTP_TIMEOUT=600"
uv pip install --python "%PY%" -e ".[build]"
if not errorlevel 1 goto :deps_ready
echo       uv install failed; falling back to pip...

:install_with_pip
"%PY%" -m pip install --disable-pip-version-check -e ".[build]"
if errorlevel 1 (
    echo.
    echo ERROR: Dependency installation failed. Check the network connection and retry.
    goto :fail
)

:deps_ready
echo [3/3] Building the single-file executable with PyInstaller...
if exist "%DIST_EXE%" del /f /q "%DIST_EXE%" >nul 2>nul

"%PY%" -m PyInstaller --noconfirm --clean --distpath "%CD%\dist" --workpath "%CD%\build\pyinstaller-onefile" "packaging\recorder_onefile.spec"
if errorlevel 1 (
    echo.
    echo ERROR: PyInstaller build failed. See the messages above.
    goto :fail
)
if not exist "%DIST_EXE%" (
    echo.
    echo ERROR: PyInstaller completed but "%DIST_EXE%" was not produced.
    goto :fail
)

for %%I in ("%DIST_EXE%") do set "EXE_SIZE=%%~zI"
echo Verifying output...
echo.
echo ============================================================
echo  Build complete.
echo  EXE : %CD%\%DIST_EXE%
echo  Size: %EXE_SIZE% bytes
echo  Double-click Recorder.exe to run. No .venv or Python is needed on the target PC.
echo  The local transcription model is downloaded on first use if it is not cached.
echo  NOTE: This single exe is unsigned; SmartScreen may warn on first launch.
echo  For attribution and limitations, see README.md and THIRD_PARTY_NOTICES.md in the source repository.
echo ============================================================
if not defined NO_PAUSE pause
exit /b 0

:fail
echo.
echo ============================================================
echo  BUILD FAILED
echo ============================================================
if not defined NO_PAUSE pause
exit /b 1
