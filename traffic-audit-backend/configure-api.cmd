@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "AUDIT_SETUP_PYTHON=%~dp0.venv\Scripts\python.exe"
if exist "%AUDIT_SETUP_PYTHON%" goto python_ready
echo Python environment was not found. Please contact the project assistant.
pause
exit /b 1

:python_ready
if /i "%~1"=="--check" goto check_environment
"%AUDIT_SETUP_PYTHON%" -m scripts.configure_transcend
set "AUDIT_SETUP_EXIT=%ERRORLEVEL%"
if not "%AUDIT_SETUP_EXIT%"=="0" echo Configuration did not finish. Please share the error message, not your key.
pause
exit /b %AUDIT_SETUP_EXIT%

:check_environment
"%AUDIT_SETUP_PYTHON%" -m scripts.configure_transcend --check
exit /b %ERRORLEVEL%
