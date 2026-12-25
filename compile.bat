@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo  Recorder - compile the single-file Windows executable
echo ============================================================
echo.
call "%~dp0build_exe.bat" %*
set "RECORDER_BUILD_EXIT=%ERRORLEVEL%"
if not "%RECORDER_BUILD_EXIT%"=="0" exit /b %RECORDER_BUILD_EXIT%
exit /b 0
