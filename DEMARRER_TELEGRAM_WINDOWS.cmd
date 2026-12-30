@echo off
setlocal
cd /d "%~dp0"
if not exist "backend\.venv\Scripts\python.exe" (
    echo Lance d'abord INSTALLER_WINDOWS.cmd
    pause
    exit /b 1
)
chcp 65001 >nul
"backend\.venv\Scripts\python.exe" -X utf8 "backend\scripts\serve_telegram.py" --history %*
set "connector_status=%ERRORLEVEL%"
pause
exit /b %connector_status%
